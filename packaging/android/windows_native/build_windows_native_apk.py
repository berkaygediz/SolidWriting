# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Android builder for SolidWriting (Python 3.14 + PySide6 6.12.1).

Compiles the thin JNI Qt/Python entry library with the Android NDK, stages
PySide6/Qt6, PyJNIus plus Chaquopy Python 3.14 binaries with ``lib*.so`` Android
PackageManager compatibility and 16 KiB ELF alignment for 64-bit ABIs only
(``arm64-v8a`` and ``x86_64``), stages the required PDF runtime
(reportlab/Pillow/uharfbuzz/charset-normalizer) and the full legal payload, and
assembles the debug test APK or a release AAB signed only with a user-supplied
upload keystore.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path

DEFAULT_APPLICATION_ID = "io.github.berkaygediz.solidwriting"
ANDROID_NAMESPACE = DEFAULT_APPLICATION_ID
DEFAULT_COMPILE_SDK = 36
DEFAULT_TARGET_SDK = 36
DEFAULT_MIN_SDK = 26
DEFAULT_NDK_VERSION = "30.0.16248370"
DEFAULT_BUILD_TOOLS_VERSION = "37.0.0"
ANDROID_GRADLE_PLUGIN_VERSION = "9.5.3"
GRADLE_VERSION = "9.9.4"
GRADLE_DISTRIBUTION_SHA256 = (
    "b2e9488498a2495d12f499d55c9a16fc48b1961ef051d384e13276e333de9f9b"
)
# A51 target list: Android builds are 64-bit only. Python 3.14/PySide6 6.12.1
# publish 64-bit Android artifacts only, so armeabi-v7a is explicitly rejected.
ANDROID_TARGET_ABIS = ("arm64-v8a", "x86_64")
ANDROID_BUILDABLE_ABIS = ("arm64-v8a", "x86_64")
ABI_SLUGS = {
    "arm64-v8a": "arm64_v8a",
    "x86_64": "x86_64",
}
ABI_CHAQUOPY = {
    "arm64-v8a": "arm64-v8a",
    "x86_64": "x86_64",
}
ABI_ELF_MACHINE = {
    "arm64-v8a": (2, 183),  # ELFCLASS64, EM_AARCH64
    "x86_64": (2, 62),  # ELFCLASS64, EM_X86_64
}
PYSIDE_VERSION = "6.12.1"
PYTHON_VERSION = "3.14.8"
CHAQUOPY_BUILD = "0"
PYJNIUS_VERSION = "1.9.0"
PYJNIUS_NATIVE_MODULE = "jnius.jnius"
PYJNIUS_NATIVE_LIB = "libpyext_jnius_jnius.so"
PYJNIUS_WHEELS = {
    "arm64-v8a": (
        "pyjnius-1.9.0-cp314-cp314-android_24_arm64_v8a.whl",
        "https://files.pythonhosted.org/packages/2b/44/"
        "f69a886b8071e9c4f53137a14af39d63c0e312c1412997fd13d3954626d7/"
        "pyjnius-1.9.0-cp314-cp314-android_24_arm64_v8a.whl",
        "b75c19dec33cf7b255333b3b447dc2e3a55d8da1e695445f8cdba307df5e7e68",
    ),
    "x86_64": (
        "pyjnius-1.9.0-cp314-cp314-android_24_x86_64.whl",
        "https://files.pythonhosted.org/packages/9b/bd/"
        "e558125ef40e04f3032a7c4c9b32a08b963c757140f61cfd6c938be8bc01/"
        "pyjnius-1.9.0-cp314-cp314-android_24_x86_64.whl",
        "529ad706eba5684008b2d028c41c4e77e24ffae49631afd0e886b04f3f2f2a17",
    ),
}
REQUIRED_PYJNIUS_PURE_FILES = (
    "jnius/__init__.py",
    "jnius/env.py",
    "jnius/reflect.py",
    "jnius/signatures.py",
    "jnius_config/__init__.py",
    "jnius_config/env.py",
)
UNIFIED_LIBS_ROOT_PACKAGES = (
    "unicode_text",
    "xml",
    "cfb",
    "odttf",
    "ooxml_crypto",
    "table_formula",
    "hyphenation",
    "textprep",
    "math",
    "msdoc",
    "ooxml",
    "opc",
    "metafile",
    "svg",
)
REQUIRED_UNIFIED_LIBS_FILES = (
    "__init__.py",
    *(f"{package}/__init__.py" for package in UNIFIED_LIBS_ROOT_PACKAGES),
    "xml/nodes.py",
    "ooxml/wml/__init__.py",
    "ooxml/chart_writer.py",
    "ooxml/diagrams.py",
)

LEGAL_ROOT_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
)
PDF_PURE_PACKAGES = ("reportlab", "charset_normalizer", "PIL", "uharfbuzz")
REQUIRED_PDF_PURE_FILES = (
    "reportlab/__init__.py",
    "reportlab/pdfgen/canvas.py",
    "reportlab/pdfbase/pdfdoc.py",
    "PIL/__init__.py",
    "PIL/Image.py",
    "PIL/WebPImagePlugin.py",
    "charset_normalizer/__init__.py",
    "uharfbuzz/__init__.py",
)
PDF_NATIVE_MODULES = (
    ("PIL._imaging", "PIL", "_imaging*.so"),
    ("PIL._webp", "PIL", "_webp*.so"),
    ("uharfbuzz._harfbuzz", "uharfbuzz", "_harfbuzz*.so"),
)
PDF_RUNTIME_MODES = ("required", "auto", "disabled")


class BuildConfigurationError(RuntimeError):
    """Deterministic build preflight failure with an actionable message."""


class MissingAndroidNativeArtifact(BuildConfigurationError):
    """A native dependency for the target Android ABI is not available."""


class SigningConfigurationError(BuildConfigurationError):
    """Release signing credentials are missing or invalid."""


class AndroidSigningConfig:
    __slots__ = ("keystore", "store_password", "key_alias", "key_password")

    def __init__(
        self,
        keystore: Path,
        store_password: str,
        key_alias: str,
        key_password: str,
    ) -> None:
        self.keystore = keystore
        self.store_password = store_password
        self.key_alias = key_alias
        self.key_password = key_password


class PdfRuntimeStage:
    __slots__ = ("enabled", "pure_files", "native_modules", "versions", "reason")

    def __init__(
        self,
        enabled: bool,
        pure_files: Sequence[tuple[str, Path]] = (),
        native_modules: Sequence[tuple[str, Path]] = (),
        versions: Mapping[str, str] | None = None,
        reason: str | None = None,
    ) -> None:
        self.enabled = enabled
        self.pure_files = tuple(pure_files)
        self.native_modules = tuple(native_modules)
        self.versions = dict(versions or {})
        self.reason = reason


def pyside_wheel_url(abi: str) -> str:
    wheel_abi = "aarch64" if abi == "arm64-v8a" else "x86_64"
    return (
        "https://download.qt.io/official_releases/QtForPython/pyside6/"
        f"pyside6-{PYSIDE_VERSION}-{PYSIDE_VERSION}-cp310-abi3-android_{wheel_abi}.whl"
    )


def shiboken_wheel_url(abi: str) -> str:
    wheel_abi = "aarch64" if abi == "arm64-v8a" else "x86_64"
    return (
        "https://download.qt.io/official_releases/QtForPython/shiboken6/"
        f"shiboken6-{PYSIDE_VERSION}-{PYSIDE_VERSION}-cp310-abi3-android_{wheel_abi}.whl"
    )


def chaquopy_target_url(abi: str) -> str:
    target_abi = ABI_CHAQUOPY[abi]
    return (
        "https://repo1.maven.org/maven2/com/chaquo/python/target/"
        f"{PYTHON_VERSION}-{CHAQUOPY_BUILD}/"
        f"target-{PYTHON_VERSION}-{CHAQUOPY_BUILD}-{target_abi}.zip"
    )


def chaquopy_stdlib_url() -> str:
    return (
        "https://repo1.maven.org/maven2/com/chaquo/python/target/"
        f"{PYTHON_VERSION}-{CHAQUOPY_BUILD}/"
        f"target-{PYTHON_VERSION}-{CHAQUOPY_BUILD}-stdlib.zip"
    )


PYSIDE_WHEEL_URL = pyside_wheel_url("arm64-v8a")
SHIBOKEN_WHEEL_URL = shiboken_wheel_url("arm64-v8a")
CHAQUOPY_TARGET_URL = chaquopy_target_url("arm64-v8a")
CHAQUOPY_STDLIB_URL = chaquopy_stdlib_url()

def qt_root_libs(abi: str = "arm64-v8a") -> tuple[str, ...]:
    """Qt shared libraries needed by SolidWriting (Core/Gui/Widgets/Svg/PrintSupport/Network)."""
    return tuple(
        f"{name}_{abi}.so"
        for name in (
            "libQt6Core",
            "libQt6Gui",
            "libQt6Widgets",
            "libQt6Svg",
            "libQt6SvgWidgets",
            "libQt6PrintSupport",
            "libQt6Network",
            "libQt6OpenGL",
            "libQt6OpenGLWidgets",
        )
    )


def qt_plugins(abi: str = "arm64-v8a") -> tuple[str, ...]:
    return tuple(
        template.format(abi=abi)
        for template in (
            "PySide6/Qt/plugins/platforms/libplugins_platforms_qtforandroid_{abi}.so",
            "PySide6/Qt/plugins/styles/libplugins_styles_qandroidstyle_{abi}.so",
            "PySide6/Qt/plugins/iconengines/libplugins_iconengines_qsvgicon_{abi}.so",
            "PySide6/Qt/plugins/imageformats/libplugins_imageformats_qjpeg_{abi}.so",
            "PySide6/Qt/plugins/imageformats/libplugins_imageformats_qgif_{abi}.so",
            "PySide6/Qt/plugins/imageformats/libplugins_imageformats_qsvg_{abi}.so",
            "PySide6/Qt/plugins/imageformats/libplugins_imageformats_qwebp_{abi}.so",
            "PySide6/Qt/plugins/tls/libplugins_tls_qcertonlybackend_{abi}.so",
            "PySide6/Qt/plugins/networkinformation/"
            "libplugins_networkinformation_qandroidnetworkinformation_{abi}.so",
        )
    )


ROOT_QT_LIBS = qt_root_libs("arm64-v8a")
QT_PLUGINS = qt_plugins("arm64-v8a")

QT_JARS = (
    "PySide6/jar/Qt6Android.jar",
    "PySide6/jar/Qt6AndroidBindings.jar",
    "PySide6/jar/Qt6AndroidNetwork.jar",
    "PySide6/jar/Qt6AndroidNetworkInformationBackend.jar",
)

PYSIDE_EXTENSION_MODULES = (
    ("shiboken6.Shiboken", "shiboken6/Shiboken.abi3.so"),
    ("PySide6.QtCore", "PySide6/QtCore.abi3.so"),
    ("PySide6.QtGui", "PySide6/QtGui.abi3.so"),
    ("PySide6.QtWidgets", "PySide6/QtWidgets.abi3.so"),
    ("PySide6.QtSvg", "PySide6/QtSvg.abi3.so"),
    ("PySide6.QtSvgWidgets", "PySide6/QtSvgWidgets.abi3.so"),
    ("PySide6.QtPrintSupport", "PySide6/QtPrintSupport.abi3.so"),
    ("PySide6.QtNetwork", "PySide6/QtNetwork.abi3.so"),
    ("PySide6.QtOpenGL", "PySide6/QtOpenGL.abi3.so"),
    ("PySide6.QtOpenGLWidgets", "PySide6/QtOpenGLWidgets.abi3.so"),
)

_ELF_SO_RE = re.compile(rb"lib[A-Za-z0-9_.+-]+\.so(?:\.[0-9]+)?")


def find_sdk_root(explicit: str | None = None) -> Path:
    """Locate the installed Android SDK directory on Windows."""
    if explicit:
        p = Path(explicit)
        if p.is_dir():
            return p
    for candidate in (
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
    ):
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    raise FileNotFoundError("Android SDK not found; set ANDROID_HOME or pass --sdk.")


def find_ndk_dir(sdk_root: Path, preferred: str = DEFAULT_NDK_VERSION) -> Path:
    """Select NDK r30 (matching Qt 6.12.1 libc++) or the highest installed NDK."""
    ndk_base = sdk_root / "ndk"
    pref = ndk_base / preferred
    if pref.is_dir():
        return pref
    if ndk_base.is_dir():
        dirs = sorted((d for d in ndk_base.iterdir() if d.is_dir()), reverse=True)
        if dirs:
            return dirs[0]
    raise FileNotFoundError(f"Android NDK not found under {ndk_base}")


def find_jdk_home() -> Path:
    """Locate JDK 17+ (AGP 9.5 requires JDK 17; Gradle 9.9 supports 17-27)."""
    env_home = os.environ.get("JAVA_HOME")
    if env_home and (Path(env_home) / "bin" / "java.exe").is_file():
        return Path(env_home)
    for base in (Path(r"C:\Program Files\Microsoft"), Path(r"C:\Program Files\Java")):
        if base.is_dir():
            jdks = sorted(
                (d for d in base.iterdir() if d.is_dir() and "jdk-17" in d.name.lower()),
                reverse=True,
            )
            if jdks and (jdks[0] / "bin" / "java.exe").is_file():
                return jdks[0]
    java_bin = shutil.which("java")
    if java_bin:
        return Path(java_bin).resolve().parent.parent
    raise FileNotFoundError("JDK 17+ not found; set JAVA_HOME.")


def find_cmake_and_ninja(sdk_root: Path) -> tuple[Path, Path]:
    """Locate Android SDK CMake & Ninja binaries."""
    cmake_root = sdk_root / "cmake"
    if cmake_root.is_dir():
        versions = sorted((d for d in cmake_root.iterdir() if d.is_dir()), reverse=True)
        for ver in versions:
            cm = ver / "bin" / "cmake.exe"
            nj = ver / "bin" / "ninja.exe"
            if cm.is_file() and nj.is_file():
                return cm, nj
    cm_which = shutil.which("cmake")
    nj_which = shutil.which("ninja")
    if cm_which and nj_which:
        return Path(cm_which), Path(nj_which)
    raise FileNotFoundError(f"CMake/Ninja not found under {cmake_root}")


def _gradle_install_candidates(
    gradle_root: Path,
) -> list[tuple[tuple[int, ...], int, Path]]:
    """Collect ``gradle-<version>/bin/gradle.bat`` installs under ``gradle_root``.

    Returns tuples of (version tuple, stable flag, gradle.bat path). Pre-release
    directories (rc, milestone, snapshot, nightly) are flagged as non-stable so a
    stable release always wins when both are installed.
    """
    candidates: list[tuple[tuple[int, ...], int, Path]] = []
    if not gradle_root.is_dir():
        return candidates
    for directory in gradle_root.iterdir():
        if not directory.is_dir():
            continue
        match = re.fullmatch(
            r"gradle-(\d+(?:\.\d+)*)(?:-([A-Za-z][A-Za-z0-9.+_-]*))?", directory.name
        )
        if match is None:
            continue
        bat = directory / "bin" / "gradle.bat"
        if not bat.is_file():
            continue
        version = tuple(int(part) for part in match.group(1).split("."))
        stable = 1 if match.group(2) is None else 0
        candidates.append((version, stable, bat))
    return candidates


def find_gradle_bat(gradle_root: Path | None = None) -> Path:
    """Locate the newest stable installed gradle.bat, then fall back to PATH."""
    roots: list[Path] = []
    env_bat: Path | None = None
    if gradle_root is not None:
        roots.append(gradle_root)
    else:
        env_gradle_home = os.environ.get("GRADLE_HOME", "").strip()
        if env_gradle_home:
            env_home = Path(env_gradle_home)
            candidate_bat = env_home / "bin" / "gradle.bat"
            if candidate_bat.is_file():
                env_bat = candidate_bat
                roots.append(env_home.parent)
        roots.append(Path(r"C:\Gradle"))

    candidates: list[tuple[tuple[int, ...], int, Path]] = []
    seen_roots: set[Path] = set()
    for root in roots:
        resolved = root.resolve() if root.exists() else root
        if resolved in seen_roots:
            continue
        seen_roots.add(resolved)
        candidates.extend(_gradle_install_candidates(root))

    if candidates:
        stable = [candidate for candidate in candidates if candidate[1] == 1]
        pool = stable or candidates
        pool.sort(key=lambda candidate: candidate[0], reverse=True)
        return pool[0][2]

    if env_bat is not None:
        return env_bat

    found = shutil.which("gradle.bat") or shutil.which("gradle")
    if found:
        return Path(found)
    raise FileNotFoundError(
        f"gradle.bat not found under C:\\Gradle\\gradle-{GRADLE_VERSION}\\bin or on PATH; "
        f"install Gradle {GRADLE_VERSION}."
    )


def find_build_tools(sdk_root: Path) -> Path:
    """Locate the highest installed Android SDK build-tools folder containing zipalign."""
    bt_dir = sdk_root / "build-tools"
    if bt_dir.is_dir():
        for ver in sorted((d for d in bt_dir.iterdir() if d.is_dir()), reverse=True):
            if (ver / "zipalign.exe").is_file() and (ver / "apksigner.bat").is_file():
                return ver
    raise FileNotFoundError(f"Android build-tools with zipalign+apksigner missing in {bt_dir}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_cached_file(
    cache_dir: Path,
    filename: str,
    url: str,
    *,
    sha256: str | None = None,
) -> Path:
    """Download an artifact to cache_dir if absent and verify optional SHA-256."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / filename
    if dest.is_file() and dest.stat().st_size > 10_000:
        if sha256 is not None and _sha256_file(dest) != sha256:
            raise BuildConfigurationError(
                f"Cached {filename} checksum mismatch: expected {sha256}."
            )
        return dest
    print(f"[cache] Downloading {filename} ...")
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    if sha256 is not None and _sha256_file(tmp) != sha256:
        tmp.unlink(missing_ok=True)
        raise BuildConfigurationError(
            f"Downloaded {filename} checksum mismatch: expected {sha256}."
        )
    tmp.replace(dest)
    return dest


def pyjnius_wheel_spec(abi: str) -> tuple[str, str, str]:
    """Return the pinned PyJNIus wheel filename, URL and SHA-256 for ``abi``."""
    if abi not in ANDROID_BUILDABLE_ABIS or abi not in PYJNIUS_WHEELS:
        raise BuildConfigurationError(
            f"Unsupported PyJNIus Android ABI {abi!r}; buildable ABIs are "
            f"{', '.join(ANDROID_BUILDABLE_ABIS)}"
        )
    return PYJNIUS_WHEELS[abi]


def resolve_pyjnius_wheel(cache_dir: Path, abi: str) -> Path:
    """Download and verify the pinned PyJNIus Android wheel for ``abi``."""
    filename, url, sha256 = pyjnius_wheel_spec(abi)
    return ensure_cached_file(cache_dir, filename, url, sha256=sha256)


def read_repo_version(repo_root: Path) -> str:
    """Read the single release version from ``VERSION`` (decision A16/A26)."""
    path = repo_root / "VERSION"
    if not path.is_file():
        raise BuildConfigurationError(f"VERSION file is missing: {path}")
    value = path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise BuildConfigurationError(f"VERSION must be MAJOR.MINOR.PATCH, got {value!r}")
    return value


def _select_site_packages(candidates: Sequence[Path]) -> Path:
    """Pick the first existing site-packages tree with the PDF stack, else first."""
    for candidate in candidates:
        if candidate.is_dir() and all(
            (candidate / package).is_dir() for package in PDF_PURE_PACKAGES
        ):
            return candidate
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def resolve_build_site_packages(repo_root: Path) -> Path:
    """Return the site-packages tree supplying the PDF pure-Python packages.

    Prefer the executing interpreter's environment when it carries the PDF
    stack (editable worktrees can have a bare repo ``.venv``), then the repo
    virtualenv, then the interpreter's site-packages as the fallback path.
    """
    import sysconfig

    return _select_site_packages(
        (
            Path(sysconfig.get_paths()["purelib"]),
            repo_root / ".venv" / "Lib" / "site-packages",
        )
    )


def android_version_code(version: str, build: int = 0) -> int:
    """Derive Android versionCode using the A26 formula."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise BuildConfigurationError(f"Invalid semantic version: {version!r}")
    if build < 0 or build > 99:
        raise BuildConfigurationError("Android build component must be in 0..99")
    major, minor, patch = (int(part) for part in version.split("."))
    return major * 1_000_000 + minor * 10_000 + patch * 100 + build


def normalize_abis(abis: Sequence[str] | None) -> tuple[str, ...]:
    """Validate requested ABIs against the A51 64-bit target and buildable sets."""
    requested = tuple(abis) if abis else ANDROID_TARGET_ABIS
    result: list[str] = []
    for abi in requested:
        if abi not in ANDROID_TARGET_ABIS:
            if abi == "armeabi-v7a":
                raise BuildConfigurationError(
                    f"ABI {abi} has no Android wheels for Python {PYTHON_VERSION} / "
                    f"PySide6 {PYSIDE_VERSION} (64-bit only); buildable ABIs are "
                    f"{', '.join(ANDROID_BUILDABLE_ABIS)}"
                )
            raise BuildConfigurationError(
                f"Unsupported Android ABI {abi!r}; target ABIs are {', '.join(ANDROID_TARGET_ABIS)}"
            )
        if abi not in ANDROID_BUILDABLE_ABIS:
            raise BuildConfigurationError(
                f"ABI {abi} is not buildable; buildable ABIs are "
                f"{', '.join(ANDROID_BUILDABLE_ABIS)}"
            )
        if abi not in result:
            result.append(abi)
    return tuple(result)


def _zip_entry(name: str, data: bytes) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    return info


def _dist_version(site_packages_dir: Path, dist_name: str) -> str | None:
    wanted = dist_name.lower().replace("-", "_")
    if not site_packages_dir.is_dir():
        return None
    for candidate in sorted(site_packages_dir.iterdir()):
        if not candidate.is_dir() or not candidate.name.endswith(".dist-info"):
            continue
        parts = candidate.name[:-10].split("-")
        if len(parts) >= 2 and parts[0].lower().replace("-", "_") == wanted:
            return parts[1]
    return None


def _is_android_elf(path: Path, abi: str) -> bool:
    try:
        header = path.read_bytes()[:20]
    except OSError:
        return False
    expected = ABI_ELF_MACHINE[abi]
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return False
    return (header[4], int.from_bytes(header[18:20], "little")) == expected


def _elf_load_alignment(path: Path) -> int:
    """Return the largest ``PT_LOAD`` alignment advertised by a 64-bit ELF image."""
    try:
        with path.open("rb") as handle:
            header = handle.read(64)
            if (
                len(header) < 64
                or header[:4] != b"\x7fELF"
                or header[4] != 2
                or header[5] != 1
            ):
                return 0
            phoff = int.from_bytes(header[32:40], "little")
            phentsize = int.from_bytes(header[54:56], "little")
            phnum = int.from_bytes(header[56:58], "little")
            if phentsize < 56 or phnum == 0:
                return 0
            alignment = 0
            for index in range(phnum):
                handle.seek(phoff + index * phentsize)
                entry = handle.read(phentsize)
                if len(entry) < 56:
                    return 0
                if int.from_bytes(entry[0:4], "little") != 1:
                    continue
                align = int.from_bytes(entry[48:56], "little")
                alignment = max(alignment, align)
            return alignment
    except OSError:
        return 0


def validate_pyjnius_pure_members(names: Sequence[str]) -> None:
    """Ensure a PyJNIus wheel contains the pure-Python files imported at runtime."""
    present = set(names)
    missing = [name for name in REQUIRED_PYJNIUS_PURE_FILES if name not in present]
    if missing:
        raise BuildConfigurationError(
            f"PyJNIus wheel is missing required pure-Python file(s): {', '.join(missing)}"
        )


def extract_pyjnius_native(wheel_path: Path, abi: str, jni_libs: Path) -> str:
    """Stage the ABI-specific PyJNIus JNI extension under its ``lib*.so`` name."""
    if abi not in ANDROID_BUILDABLE_ABIS:
        raise BuildConfigurationError(
            f"Unsupported PyJNIus Android ABI {abi!r}; buildable ABIs are "
            f"{', '.join(ANDROID_BUILDABLE_ABIS)}"
        )
    with zipfile.ZipFile(wheel_path) as wheel:
        names = wheel.namelist()
        validate_pyjnius_pure_members(names)
        native_members = [
            name
            for name in sorted(names)
            if name.startswith("jnius/") and name.endswith(".so")
        ]
        if len(native_members) != 1:
            raise BuildConfigurationError(
                f"PyJNIus wheel {wheel_path.name} must contain exactly one jnius/*.so "
                f"extension; found {native_members or 'none'}"
            )
        data = wheel.read(native_members[0])
    jni_libs.mkdir(parents=True, exist_ok=True)
    dest = jni_libs / PYJNIUS_NATIVE_LIB
    dest.write_bytes(data)
    try:
        if not _is_android_elf(dest, abi):
            raise BuildConfigurationError(
                f"PyJNIus extension {native_members[0]} is not a {abi} ELF shared library"
            )
        alignment = _elf_load_alignment(dest)
        if alignment < 16384:
            raise BuildConfigurationError(
                f"PyJNIus extension {native_members[0]} is not 16 KiB page aligned "
                f"(PT_LOAD alignment {alignment or 'missing'})"
            )
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return PYJNIUS_NATIVE_LIB


def _iter_pdf_pure_files(
    site_packages_dir: Path,
) -> tuple[list[tuple[str, Path]], list[str]]:
    files: list[tuple[str, Path]] = []
    missing: list[str] = []
    skip_suffixes = {".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".lib", ".la"}
    reportlab_skip = {
        "graphics/testdrawings.py",
        "graphics/testshapes.py",
        "graphics/barcode/test.py",
        "lib/testutils.py",
    }
    for package in PDF_PURE_PACKAGES:
        root = site_packages_dir / package
        if not root.is_dir():
            missing.append(package)
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            rel_in_pkg = path.relative_to(root)
            if "__pycache__" in rel_in_pkg.parts:
                continue
            if path.suffix.lower() in skip_suffixes:
                continue
            if package == "reportlab":
                if rel_in_pkg.parts and rel_in_pkg.parts[0] == "fonts":
                    continue
                if path.suffix != ".py":
                    continue
                if rel_in_pkg.as_posix() in reportlab_skip:
                    continue
            elif path.suffix != ".py":
                continue
            archive_name = path.relative_to(site_packages_dir).as_posix()
            files.append((archive_name, path))
    return files, missing


def _collect_native_so(root: Path, abi: str) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for package in ("PIL", "uharfbuzz"):
        pkg_dir = root / package
        if not pkg_dir.is_dir():
            continue
        for so_path in sorted(pkg_dir.glob("*.so")):
            if not so_path.is_file():
                continue
            module_leaf = so_path.name.split(".", 1)[0]
            fullname = f"{package}.{module_leaf}"
            if not _is_android_elf(so_path, abi):
                raise BuildConfigurationError(
                    f"Native extension {so_path} is not an ELF shared library for {abi}"
                )
            found[fullname] = so_path
    return found


def _collect_wheel_native(
    wheel_dirs: Sequence[Path],
    abi: str,
    site_packages_dir: Path,
    extract_dir: Path,
) -> dict[str, Path]:
    abi_slug = ABI_SLUGS[abi]
    expected_versions = {
        "pillow": _dist_version(site_packages_dir, "Pillow"),
        "uharfbuzz": _dist_version(site_packages_dir, "uharfbuzz"),
    }
    found: dict[str, Path] = {}
    candidates: list[Path] = []
    for directory in wheel_dirs:
        if not directory.is_dir():
            continue
        for pattern in ("pillow-*.whl", "Pillow-*.whl", "uharfbuzz-*.whl"):
            for wheel in sorted(directory.glob(pattern)):
                name = wheel.name.lower()
                if "android" in name and abi_slug in name:
                    candidates.append(wheel)
    seen: set[Path] = set()
    for wheel in sorted(set(candidates), key=lambda p: p.name.lower()):
        if wheel in seen:
            continue
        seen.add(wheel)
        parts = wheel.name.split("-")
        dist_key = parts[0].lower()
        wheel_version = parts[1] if len(parts) > 1 else ""
        expected = expected_versions.get(dist_key)
        if expected is not None and wheel_version and wheel_version != expected:
            raise BuildConfigurationError(
                f"Android wheel {wheel.name} version {wheel_version} does not match "
                f"staged {dist_key} version {expected}"
            )
        package = "PIL" if dist_key == "pillow" else "uharfbuzz"
        with zipfile.ZipFile(wheel) as zf:
            for member in sorted(zf.namelist()):
                if not member.startswith(f"{package}/") or not member.endswith(".so"):
                    continue
                if ".." in Path(member).parts:
                    continue
                leaf = Path(member).name
                module_leaf = leaf.split(".", 1)[0]
                fullname = f"{package}.{module_leaf}"
                if fullname in found:
                    continue
                dest = extract_dir / wheel.stem / member
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(member))
                if not _is_android_elf(dest, abi):
                    raise BuildConfigurationError(
                        f"Wheel {wheel.name} member {member} is not a valid {abi} ELF"
                    )
                found[fullname] = dest
    return found


def resolve_pdf_native_modules(
    cache_dir: Path | None,
    abi: str,
    *,
    native_dir: Path | None = None,
    extract_dir: Path | None = None,
    site_packages_dir: Path | None = None,
) -> dict[str, Path]:
    """Locate native Pillow/uharfbuzz Android extensions for ``abi``.

    Accepted sources (in order): explicit/native directory with package
    subdirectories, ``SOLIDWRITING_ANDROID_PDF_NATIVE_DIR``, ``cache_dir/
    android_pdf_native/<abi>``, then Android wheels in the cache. A missing or
    wrong-architecture artifact raises a clear build error; nothing is faked.
    """
    site_pkg = site_packages_dir or Path(".")
    search_dirs: list[Path] = []
    env_native = os.environ.get("SOLIDWRITING_ANDROID_PDF_NATIVE_DIR", "").strip()
    for candidate in (
        native_dir,
        Path(env_native) if env_native else None,
        cache_dir / "android_pdf_native" / abi if cache_dir is not None else None,
        cache_dir / "android_pdf_native" if cache_dir is not None else None,
    ):
        if candidate is not None and candidate.is_dir() and candidate not in search_dirs:
            search_dirs.append(candidate)

    found: dict[str, Path] = {}
    for directory in search_dirs:
        root = directory / abi if (directory / abi).is_dir() else directory
        found.update(_collect_native_so(root, abi))

    missing = [module for module, _pkg, _pattern in PDF_NATIVE_MODULES if module not in found]
    if missing:
        wheel_dirs = list(search_dirs)
        if cache_dir is not None:
            wheel_dirs.extend([cache_dir, cache_dir / "wheels"])
        extraction_root = extract_dir or (
            cache_dir / "android_pdf_native" / abi / "extracted"
            if cache_dir is not None
            else Path.cwd() / "build" / "android_pdf_native" / abi
        )
        try:
            found.update(_collect_wheel_native(wheel_dirs, abi, site_pkg, extraction_root))
        except zipfile.BadZipFile as exc:
            raise BuildConfigurationError(f"Invalid Android PDF wheel: {exc}") from exc
        missing = [module for module, _pkg, _pattern in PDF_NATIVE_MODULES if module not in found]

    if missing:
        abi_slug = ABI_SLUGS[abi]
        searched = ", ".join(str(p) for p in search_dirs) or "(none)"
        raise MissingAndroidNativeArtifact(
            f"Android PDF runtime is enabled but native extension(s) {', '.join(missing)} "
            f"for ABI {abi} are missing. Place prebuilt Android wheels "
            f"(pillow-<version>-*android*{abi_slug}*.whl, "
            f"uharfbuzz-<version>-*android*{abi_slug}*.whl) or an extracted "
            f"PIL/_imaging*.so + PIL/_webp*.so + uharfbuzz/_harfbuzz*.so tree in "
            f"the cache/native directory, or build explicitly with "
            "--pdf-runtime disabled. "
            f"Searched: {searched}"
        )
    return found


def stage_pdf_runtime(
    site_packages_dir: Path,
    abi: str,
    *,
    mode: str = "required",
    native_dir: Path | None = None,
    cache_dir: Path | None = None,
    extract_dir: Path | None = None,
) -> PdfRuntimeStage:
    """Stage pure-Python and native PDF runtime pieces for the Android APK."""
    if mode not in PDF_RUNTIME_MODES:
        raise BuildConfigurationError(
            f"pdf runtime mode must be one of {', '.join(PDF_RUNTIME_MODES)}"
        )
    if mode == "disabled":
        return PdfRuntimeStage(
            enabled=False,
            reason="PDF runtime disabled by --pdf-runtime disabled (no PDF packages staged)",
        )
    pure_files, missing_pure = _iter_pdf_pure_files(site_packages_dir)
    if missing_pure:
        message = (
            "Missing pure-Python PDF packages in site-packages: "
            + ", ".join(missing_pure)
            + " (install the pdf extra into the build environment)"
        )
        if mode == "required":
            raise BuildConfigurationError(message)
        return PdfRuntimeStage(enabled=False, reason=message)
    present = {arc for arc, _path in pure_files}
    missing_modules = [arc for arc in REQUIRED_PDF_PURE_FILES if arc not in present]
    if missing_modules:
        message = (
            "PDF packages are incomplete; missing required module files: "
            + ", ".join(missing_modules)
        )
        if mode == "required":
            raise BuildConfigurationError(message)
        return PdfRuntimeStage(enabled=False, reason=message)
    try:
        native = resolve_pdf_native_modules(
            cache_dir,
            abi,
            native_dir=native_dir,
            extract_dir=extract_dir,
            site_packages_dir=site_packages_dir,
        )
    except MissingAndroidNativeArtifact as exc:
        if mode == "required":
            raise
        return PdfRuntimeStage(enabled=False, reason=str(exc))
    versions: dict[str, str] = {}
    for dist_name, key in (
        ("reportlab", "reportlab"),
        ("Pillow", "Pillow"),
        ("uharfbuzz", "uharfbuzz"),
        ("charset-normalizer", "charset-normalizer"),
        ("fontTools", "fontTools"),
    ):
        version = _dist_version(site_packages_dir, dist_name)
        if version is not None:
            versions[key] = version
    return PdfRuntimeStage(
        enabled=True,
        pure_files=tuple(pure_files),
        native_modules=tuple(sorted(native.items())),
        versions=versions,
    )


def generate_data_extraction_rules_xml() -> str:
    """Deny cloud backup and device transfer of all app data (A28/A29)."""
    domains = ("root", "file", "database", "sharedpref", "external")
    excludes = "\n".join(
        f'        <exclude domain="{domain}" path="." />' for domain in domains
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<data-extraction-rules>\n"
        "    <cloud-backup>\n"
        f"{excludes}\n"
        "    </cloud-backup>\n"
        "    <device-transfer>\n"
        f"{excludes}\n"
        "    </device-transfer>\n"
        "</data-extraction-rules>\n"
    )


def generate_backup_rules_xml() -> str:
    """Legacy (API 26-30) full-backup exclusion rules."""
    domains = ("root", "file", "database", "sharedpref", "external")
    excludes = "\n".join(
        f'    <exclude domain="{domain}" path="." />' for domain in domains
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<full-backup-content>\n"
        f"{excludes}\n"
        "</full-backup-content>\n"
    )


def stage_legal_assets(
    repo_root: Path,
    assets_dir: Path,
    *,
    ndk_dir: Path | None = None,
) -> tuple[str, ...]:
    """Stage the complete legal file set under ``assets/legal`` with a manifest."""
    legal_dir = assets_dir / "legal"
    if legal_dir.exists():
        shutil.rmtree(legal_dir)
    legal_dir.mkdir(parents=True, exist_ok=True)
    staged: list[str] = []

    def copy_legal(source: Path, relative: str) -> None:
        if not source.is_file():
            raise BuildConfigurationError(f"Required legal file is missing: {source}")
        dest = legal_dir / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        staged.append(relative.replace("\\", "/"))

    for name in LEGAL_ROOT_FILES:
        copy_legal(repo_root / name, name)
        # Also expose the six root legal files directly under assets/ for
        # Android asset resolvers and release audits.
        shutil.copy2(repo_root / name, assets_dir / name)

    fonts_dir = repo_root / "solidwriting" / "assets" / "fonts"
    font_licenses = sorted(fonts_dir.glob("*-LICENSE.txt")) if fonts_dir.is_dir() else []
    if not font_licenses:
        raise BuildConfigurationError(f"No bundled font license files found in {fonts_dir}")
    for license_path in font_licenses:
        copy_legal(license_path, f"fonts/{license_path.name}")

    components_dir = repo_root / "packaging" / "android" / "licenses"
    if not components_dir.is_dir():
        raise BuildConfigurationError(
            f"Android legal component directory missing: {components_dir}"
        )
    for source in sorted(components_dir.rglob("*")):
        if not source.is_file():
            continue
        rel = source.relative_to(components_dir).as_posix()
        copy_legal(source, f"components/{rel}")

    # OpenSSL uses Apache-2.0; expose the full license text beside its notice.
    copy_legal(repo_root / "LICENSE", "components/OpenSSL-LICENSE.txt")

    if ndk_dir is not None:
        ndk_notice = ndk_dir / "NOTICE"
        if not ndk_notice.is_file():
            raise BuildConfigurationError(f"Android NDK NOTICE not found: {ndk_notice}")
        copy_legal(ndk_notice, "ndk/NDK-NOTICE.txt")
        libcxx_notice = ndk_dir / "sources" / "cxx-stl" / "system" / "NOTICE"
        if libcxx_notice.is_file():
            copy_legal(libcxx_notice, "ndk/NDK-libc++-NOTICE.txt")
        toolchain_notice = (
            ndk_dir
            / "toolchains"
            / "llvm"
            / "prebuilt"
            / "windows-x86_64"
            / "NOTICE"
        )
        if toolchain_notice.is_file():
            copy_legal(toolchain_notice, "ndk/NDK-toolchain-NOTICE.txt")

    manifest_entries = []
    for rel in sorted(staged):
        path = legal_dir / rel
        manifest_entries.append(
            {
                "path": rel,
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    (legal_dir / "MANIFEST.json").write_text(
        json.dumps({"files": manifest_entries}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return tuple(sorted(staged))


def resolve_release_signing(
    env: Mapping[str, str] | None = None,
    *,
    require_exists: bool = True,
) -> AndroidSigningConfig:
    """Resolve user-supplied upload keystore credentials; never use debug keys."""
    source = os.environ if env is None else env

    def pick(*names: str) -> str:
        for name in names:
            value = source.get(name, "").strip()
            if value:
                return value
        return ""

    keystore = pick("SOLIDWRITING_ANDROID_KEYSTORE", "ANDROID_KEYSTORE")
    store_password = pick(
        "SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEYSTORE_PASSWORD"
    )
    key_alias = pick("SOLIDWRITING_ANDROID_KEY_ALIAS", "ANDROID_KEY_ALIAS")
    key_password = pick("SOLIDWRITING_ANDROID_KEY_PASSWORD", "ANDROID_KEY_PASSWORD")
    missing = []
    if not keystore:
        missing.append("SOLIDWRITING_ANDROID_KEYSTORE")
    if not store_password:
        missing.append("SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD")
    if not key_alias:
        missing.append("SOLIDWRITING_ANDROID_KEY_ALIAS")
    if not key_password:
        missing.append("SOLIDWRITING_ANDROID_KEY_PASSWORD")
    if missing:
        raise SigningConfigurationError(
            "Release signing requires user upload-keystore credentials in environment: "
            + ", ".join(missing)
            + ". Debug signing is never used for release builds."
        )
    keystore_path = Path(keystore).expanduser()
    if require_exists and not keystore_path.is_file():
        raise SigningConfigurationError(
            f"Release upload keystore not found: {keystore_path}"
        )
    return AndroidSigningConfig(
        keystore=keystore_path,
        store_password=store_password,
        key_alias=key_alias,
        key_password=key_password,
    )


def generate_root_build_gradle() -> str:
    """Build the generated root ``build.gradle`` pinning the AGP version."""
    return (
        "plugins {\n"
        f"    id 'com.android.application' version '{ANDROID_GRADLE_PLUGIN_VERSION}' apply false\n"
        "}\n"
    )


def generate_gradle_wrapper_properties() -> str:
    """Build pinned Gradle wrapper properties for the generated project."""
    return (
        "distributionBase=GRADLE_USER_HOME\n"
        "distributionPath=wrapper/dists\n"
        f"distributionUrl=https\\://services.gradle.org/distributions/"
        f"gradle-{GRADLE_VERSION}-bin.zip\n"
        f"distributionSha256Sum={GRADLE_DISTRIBUTION_SHA256}\n"
        "zipStoreBase=GRADLE_USER_HOME\n"
        "zipStorePath=wrapper/dists\n"
    )


def generate_app_build_gradle(
    *,
    application_id: str = DEFAULT_APPLICATION_ID,
    namespace: str = ANDROID_NAMESPACE,
    version_name: str = "2.1.0",
    version_code: int = 2_010_000,
    compile_sdk: int = DEFAULT_COMPILE_SDK,
    target_sdk: int = DEFAULT_TARGET_SDK,
    min_sdk: int = DEFAULT_MIN_SDK,
    ndk_version: str = DEFAULT_NDK_VERSION,
    build_tools_version: str = DEFAULT_BUILD_TOOLS_VERSION,
    abis: Sequence[str] = ANDROID_TARGET_ABIS,
) -> str:
    """Build the generated ``app/build.gradle`` with release signing guard."""
    resolved_abis = normalize_abis(abis)
    filters = "[" + ", ".join(f"'{abi}'" for abi in resolved_abis) + "]"
    return f"""plugins {{
    id 'com.android.application'
}}

def swEnv = {{ String primary, String fallback ->
    System.getenv(primary) ?: System.getenv(fallback)
}}
def swReleaseStorePath = swEnv(
    'SOLIDWRITING_ANDROID_KEYSTORE', 'ANDROID_KEYSTORE'
)
def swReleaseStorePassword = swEnv(
    'SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD', 'ANDROID_KEYSTORE_PASSWORD'
)
def swReleaseKeyAlias = swEnv(
    'SOLIDWRITING_ANDROID_KEY_ALIAS', 'ANDROID_KEY_ALIAS'
)
def swReleaseKeyPassword = swEnv(
    'SOLIDWRITING_ANDROID_KEY_PASSWORD', 'ANDROID_KEY_PASSWORD'
)

android {{
    namespace = '{namespace}'
    compileSdk = {compile_sdk}
    buildToolsVersion = '{build_tools_version}'
    ndkVersion = '{ndk_version}'
    enableKotlin = false

    defaultConfig {{
        applicationId = '{application_id}'
        minSdk = {min_sdk}
        targetSdk = {target_sdk}
        versionCode = {version_code}
        versionName = '{version_name}'
        ndk {{
            abiFilters.addAll({filters})
        }}
    }}

    compileOptions {{
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }}

    packaging {{
        jniLibs {{
            useLegacyPackaging = true
        }}
    }}

    androidResources {{
        noCompress.addAll(['zip'])
    }}

    signingConfigs {{
        release {{
            if (swReleaseStorePath) {{
                storeFile = file(swReleaseStorePath)
                storePassword = swReleaseStorePassword
                keyAlias = swReleaseKeyAlias
                keyPassword = swReleaseKeyPassword
            }}
        }}
    }}

    buildTypes {{
        debug {{
            minifyEnabled = false
            debuggable = true
        }}
        release {{
            minifyEnabled = false
            debuggable = false
            signingConfig = signingConfigs.release
        }}
    }}
}}

dependencies {{
    implementation fileTree(dir: 'libs', include: ['*.jar'])
}}
"""


def scan_transitive_qt_libs(pyside_zf: zipfile.ZipFile, initial_libs: tuple[str, ...]) -> list[str]:
    """Resolve all Qt6 shared library names under PySide6/Qt/lib required transitively."""
    available: dict[str, str] = {}
    for entry in pyside_zf.namelist():
        if entry.startswith("PySide6/Qt/lib/") and entry.endswith(".so"):
            available[Path(entry).name] = entry

    resolved: list[str] = []
    seen: set[str] = set()
    queue: list[str] = list(initial_libs)
    while queue:
        name = queue.pop(0)
        if name in seen or name not in available:
            continue
        seen.add(name)
        resolved.append(name)
        blob = pyside_zf.read(available[name])
        for match in _ELF_SO_RE.findall(blob):
            dep = match.decode("ascii", errors="ignore")
            if dep in available and dep not in seen:
                queue.append(dep)
    return resolved


def strip_lib_prefix_suffix(filename: str) -> str:
    """Convert ``libFoo.so`` into QtLoader short name ``Foo``."""
    if filename.startswith("lib") and filename.endswith(".so"):
        return filename[3:-3]
    return filename


def generate_libs_xml_for_abis(
    entries: Sequence[tuple[str, Sequence[str], Sequence[str]]],
) -> str:
    """Build ``libs.xml`` across one or more ABIs."""
    root = ET.Element("resources")

    def add_array(name: str, items: list[str]) -> None:
        arr = ET.SubElement(root, "array", {"name": name})
        for item in items:
            el = ET.SubElement(arr, "item")
            el.text = item

    def add_string(name: str, value: str) -> None:
        el = ET.SubElement(root, "string", {"name": name})
        el.text = value

    qt_items: list[str] = []
    bundled_items: list[str] = []
    local_items: list[str] = []
    for abi, qt_lib_files, bundled_lib_files in entries:
        qt_items.extend(f"{abi};{strip_lib_prefix_suffix(n)}" for n in qt_lib_files)
        bundled_items.extend(
            f"{abi};{strip_lib_prefix_suffix(n)}" for n in bundled_lib_files
        )
        local_items.append(
            f"{abi};libplugins_platforms_qtforandroid_{abi}.so:"
            f"libplugins_styles_qandroidstyle_{abi}.so"
        )
    add_array("qt_libs", qt_items)
    add_array("bundled_libs", bundled_items)
    add_array("load_local_libs", local_items)
    add_array("static_init_classes", [])
    add_string("use_local_qt_libs", "1")
    add_string("bundle_local_qt_libs", "1")
    add_string("system_libs_prefix", "")

    ET.indent(root, space="    ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def generate_libs_xml(
    qt_lib_files: list[str],
    bundled_lib_files: list[str],
    *,
    abi: str = "arm64-v8a",
) -> str:
    """Build Qt6 Android ``res/values/libs.xml`` matching QtActivityLoader expectations."""
    return generate_libs_xml_for_abis([(abi, qt_lib_files, bundled_lib_files)])


def generate_splash_xml() -> str:
    """Build native Android windowBackground drawable with SolidWriting launcher icon."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<layer-list xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <item android:drawable="@color/sw_splash_bg" />\n'
        '    <item android:width="84dp" android:height="84dp" android:gravity="center">\n'
        '        <bitmap\n'
        '            android:gravity="fill"\n'
        '            android:src="@mipmap/ic_launcher" />\n'
        '    </item>\n'
        '</layer-list>\n'
    )


def generate_splash_icon_xml() -> str:
    """Build centered 96dp icon inside a transparent 288dp Android 12+ SplashScreen canvas."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<layer-list xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <item android:width="288dp" android:height="288dp">\n'
        '        <shape android:shape="rectangle">\n'
        '            <solid android:color="@android:color/transparent" />\n'
        '        </shape>\n'
        '    </item>\n'
        '    <item android:width="96dp" android:height="96dp" android:gravity="center">\n'
        '        <bitmap\n'
        '            android:gravity="fill"\n'
        '            android:src="@mipmap/ic_launcher" />\n'
        '    </item>\n'
        '</layer-list>\n'
    )


def generate_styles_xml() -> str:
    """Build splash theme and dark background color resources for SolidWritingActivity."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<resources>\n'
        '    <color name="sw_splash_bg">#181A1F</color>\n'
        '    <style name="Theme.SolidWriting.Splash" '
        'parent="@android:style/Theme.DeviceDefault.NoActionBar">\n'
        '        <item name="android:windowBackground">@drawable/splash_background</item>\n'
        '        <item name="android:windowNoTitle">true</item>\n'
        '    </style>\n'
        '</resources>\n'
    )


def generate_styles_v31_xml() -> str:
    """Build Android 12+ (API 31+) system splash theme without white circular icon halo."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<resources>\n'
        '    <style name="Theme.SolidWriting.Splash" '
        'parent="@android:style/Theme.DeviceDefault.NoActionBar">\n'
        '        <item name="android:windowBackground">@drawable/splash_background</item>\n'
        '        <item name="android:windowNoTitle">true</item>\n'
        '        <item name="android:windowSplashScreenBackground">@color/sw_splash_bg</item>\n'
        '        <item name="android:windowSplashScreenAnimatedIcon">@drawable/splash_icon</item>\n'
        '        <item name="android:windowSplashScreenIconBackgroundColor">'
        "@android:color/transparent</item>\n"
        '    </style>\n'
        '</resources>\n'
    )


def generate_manifest_xml(
    source_manifest: Path,
    *,
    application_id: str = DEFAULT_APPLICATION_ID,
    namespace: str | None = None,
    version_name: str | None = None,
    version_code: int | None = None,
) -> str:
    """Adapt tracked ``packaging/android/AndroidManifest.xml`` for SolidWritingActivity."""
    activity_namespace = namespace or application_id
    text = source_manifest.read_text(encoding="utf-8")
    # AGP 9 defines the namespace and SDK versions in build.gradle; the legacy
    # package attribute and <uses-sdk> element are rejected or warned on.
    text = re.sub(r'\s*package="[^"]+"', "", text, count=1)
    text = re.sub(r'\s*<uses-sdk\b[^>]*/>', "", text, count=1)
    activity_targets = (
        'android:name="org.qtproject.qt.android.bindings.QtActivity"',
        f'android:name="{ANDROID_NAMESPACE}.SolidWritingActivity"',
    )
    for activity_target in activity_targets:
        if activity_target in text:
            text = text.replace(
                activity_target,
                f'android:name="{activity_namespace}.SolidWritingActivity"\n'
                '            android:theme="@style/Theme.SolidWriting.Splash"',
                1,
            )
            break
    if version_name is not None:
        text = re.sub(
            r'android:versionName="[^"]*"',
            f'android:versionName="{version_name}"',
            text,
            count=1,
        )
    if version_code is not None:
        text = re.sub(
            r'android:versionCode="[^"]*"',
            f'android:versionCode="{version_code}"',
            text,
            count=1,
        )
    meta_block = (
        '            <meta-data android:name="android.app.lib_name" '
        'android:value="solidwriting" />\n'
        '            <meta-data android:name="android.app.extract_android_style" '
        'android:value="none" />\n'
        '            <meta-data android:name="android.app.background_running" '
        'android:value="false" />\n'
        "        </activity>"
    )
    text = text.replace("        </activity>", meta_block, 1)
    return text


def _validate_unified_libs_root(unified_root: Path) -> None:
    missing = [
        rel
        for rel in REQUIRED_UNIFIED_LIBS_FILES
        if not (unified_root / rel).is_file()
    ]
    if missing:
        raise RuntimeError(
            f"unified_libs package at {unified_root} is missing required files: "
            + ", ".join(missing)
        )


def _resolve_unified_libs_root(repo_root: Path) -> Path:
    sibling = repo_root.parent / "unified-libs" / "src" / "unified_libs"
    if sibling.is_dir():
        _validate_unified_libs_root(sibling)
        return sibling
    spec = importlib.util.find_spec("unified_libs")
    if spec is not None and spec.submodule_search_locations:
        root = Path(next(iter(spec.submodule_search_locations)))
        if root.is_dir():
            _validate_unified_libs_root(root)
            return root
    raise RuntimeError(
        "unified_libs package not found; clone unified-libs beside SolidWriting "
        "or install it in the build virtual environment"
    )


def package_solidwriting_zip(
    repo_root: Path,
    dest_zip: Path,
    *,
    extra_legal_dir: Path | None = None,
) -> None:
    """Create ``solidwriting_app.zip`` containing pure Python sources + packaged assets."""
    src_pkg = repo_root / "solidwriting"
    unified_root = _resolve_unified_libs_root(repo_root)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    skip_suffixes = {".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".lib", ".c"}
    skip_dirs = {"__pycache__", "tests", "tools"}
    written: set[str] = set()
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src_pkg.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(repo_root)
            if any(part in skip_dirs for part in rel.parts) or path.suffix.lower() in skip_suffixes:
                continue
            arc = rel.as_posix()
            data = path.read_bytes()
            zf.writestr(_zip_entry(arc, data), data)
            written.add(arc)
        for path in sorted(unified_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(unified_root)
            if any(part in skip_dirs for part in rel.parts) or path.suffix.lower() in skip_suffixes:
                continue
            arc = f"unified_libs/{rel.as_posix()}"
            if arc in written:
                continue
            data = path.read_bytes()
            zf.writestr(_zip_entry(arc, data), data)
            written.add(arc)

        # Root legal files extract beside solidwriting/ so About can resolve them
        # at Path(__file__).parents[2] on both desktop and Android.
        for name in LEGAL_ROOT_FILES:
            path = repo_root / name
            if path.is_file():
                data = path.read_bytes()
                zf.writestr(_zip_entry(name, data), data)
                written.add(name)

        fonts_dir = repo_root / "solidwriting" / "assets" / "fonts"
        if fonts_dir.is_dir():
            for path in sorted(fonts_dir.glob("*-LICENSE.txt")):
                arc = f"legal/fonts/{path.name}"
                if arc not in written:
                    data = path.read_bytes()
                    zf.writestr(_zip_entry(arc, data), data)
                    written.add(arc)

        if extra_legal_dir is not None and extra_legal_dir.is_dir():
            root_legal = set(LEGAL_ROOT_FILES)
            for path in sorted(extra_legal_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel_legal = path.relative_to(extra_legal_dir).as_posix()
                if rel_legal in root_legal:
                    continue
                arc = f"legal/{rel_legal}"
                if arc in written:
                    continue
                data = path.read_bytes()
                zf.writestr(_zip_entry(arc, data), data)
                written.add(arc)


def package_pyside_py_zip(
    shiboken_zf: zipfile.ZipFile,
    pyside_zf: zipfile.ZipFile,
    dest_zip: Path,
    site_packages_dir: Path | None = None,
    *,
    pdf_stage: PdfRuntimeStage | None = None,
    include_pdf_packages: bool = True,
    jnius_zf: zipfile.ZipFile | None = None,
) -> None:
    """Create ``pyside_py.zip`` containing pure-Python shiboken6/PySide6/PyJNIus/PDF deps."""
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    written: set[str] = set()
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc in sorted(shiboken_zf.namelist()):
            if arc.startswith("shiboken6/") and arc.endswith((".py", ".pyi")):
                data = shiboken_zf.read(arc)
                zf.writestr(_zip_entry(arc, data), data)
                written.add(arc)
        for arc in sorted(pyside_zf.namelist()):
            if arc.startswith("PySide6/") and arc.endswith(".py"):
                data = pyside_zf.read(arc)
                zf.writestr(_zip_entry(arc, data), data)
                written.add(arc)
        if jnius_zf is not None:
            jnius_names = jnius_zf.namelist()
            validate_pyjnius_pure_members(jnius_names)
            for arc in sorted(jnius_names):
                if (
                    arc.startswith(("jnius/", "jnius_config/"))
                    and arc.endswith(".py")
                    and arc not in written
                ):
                    data = jnius_zf.read(arc)
                    zf.writestr(_zip_entry(arc, data), data)
                    written.add(arc)
        if site_packages_dir is not None:
            fonttools_dir = site_packages_dir / "fontTools"
            if fonttools_dir.is_dir():
                for path in sorted(fonttools_dir.rglob("*")):
                    if not path.is_file():
                        continue
                    rel = path.relative_to(site_packages_dir)
                    if "__pycache__" in rel.parts or path.suffix.lower() in {
                        ".pyc",
                        ".pyo",
                        ".pyd",
                        ".so",
                    }:
                        continue
                    arc = rel.as_posix()
                    data = path.read_bytes()
                    zf.writestr(_zip_entry(arc, data), data)
                    written.add(arc)
        pure_pdf_files: list[tuple[str, Path]] = []
        if pdf_stage is not None:
            if pdf_stage.enabled:
                pure_pdf_files = list(pdf_stage.pure_files)
        elif include_pdf_packages and site_packages_dir is not None:
            pure_pdf_files, _missing = _iter_pdf_pure_files(site_packages_dir)
        for arc, path in pure_pdf_files:
            if arc in written:
                continue
            data = path.read_bytes()
            zf.writestr(_zip_entry(arc, data), data)
            written.add(arc)


def compile_native_bootstrap(
    *,
    repo_root: Path,
    cmake_exe: Path,
    ninja_exe: Path,
    ndk_dir: Path,
    py_include_dir: Path,
    py_library: Path,
    build_dir: Path,
    abi: str = "arm64-v8a",
) -> Path:
    """Compile ``libsolidwriting_<abi>.so`` with the Android NDK CMake toolchain."""
    jni_src = repo_root / "packaging" / "android" / "windows_native" / "jni"
    cmake_build = build_dir / f"cmake_{abi}"
    cache_file = cmake_build / "CMakeCache.txt"
    if cache_file.is_file():
        cache_txt = cache_file.read_text(encoding="utf-8", errors="ignore")
        if ndk_dir.as_posix() not in cache_txt and str(ndk_dir) not in cache_txt:
            shutil.rmtree(cmake_build, ignore_errors=True)
    cmake_build.mkdir(parents=True, exist_ok=True)

    toolchain = ndk_dir / "build" / "cmake" / "android.toolchain.cmake"
    cfg_cmd = [
        str(cmake_exe),
        "-G",
        "Ninja",
        f"-DCMAKE_MAKE_PROGRAM={ninja_exe}",
        f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
        f"-DANDROID_ABI={abi}",
        f"-DSW_ANDROID_ABI={abi}",
        "-DANDROID_PLATFORM=android-26",
        "-DANDROID_STL=c++_shared",
        "-DCMAKE_BUILD_TYPE=Release",
        f"-DPYTHON_INCLUDE_DIR={py_include_dir}",
        f"-DPYTHON_LIBRARY={py_library}",
        "-S",
        str(jni_src),
        "-B",
        str(cmake_build),
    ]
    subprocess.run(cfg_cmd, check=True)
    subprocess.run([str(cmake_exe), "--build", str(cmake_build), "--config", "Release"], check=True)

    out_so = cmake_build / f"libsolidwriting_{abi}.so"
    if not out_so.is_file():
        raise FileNotFoundError(f"Expected native library missing: {out_so}")
    return out_so


def build_apk(
    *,
    repo_root: Path,
    cache_dir: Path,
    sdk_root: Path,
    ndk_dir: Path,
    out_apk: Path,
    install_adb: bool = False,
    launch: bool = False,
    variant: str = "debug",
    abis: Sequence[str] | None = None,
    pdf_runtime: str = "required",
    pdf_native_dir: Path | None = None,
    compile_sdk: int = DEFAULT_COMPILE_SDK,
    target_sdk: int = DEFAULT_TARGET_SDK,
    min_sdk: int = DEFAULT_MIN_SDK,
    build_number: int = 0,
) -> Path:
    """Run the native Android build pipeline with deterministic staging and guards."""
    if variant not in {"debug", "release"}:
        raise BuildConfigurationError("variant must be 'debug' or 'release'")
    if variant == "release" and install_adb:
        raise BuildConfigurationError(
            "ADB install is only for the debug test-copy APK; release AAB is for Play upload."
        )
    if pdf_runtime not in PDF_RUNTIME_MODES:
        raise BuildConfigurationError(
            f"pdf_runtime must be one of {', '.join(PDF_RUNTIME_MODES)}"
        )

    # Preflight signing before touching SDK/JDK or writing generated files.
    release_signing: AndroidSigningConfig | None = None
    if variant == "release":
        release_signing = resolve_release_signing(os.environ)

    resolved_abis = normalize_abis(abis)
    version_name = read_repo_version(repo_root)
    version_code = android_version_code(version_name, build_number)
    raw_app_id = (
        os.environ.get("SOLIDWRITING_ANDROID_APPLICATION_ID", DEFAULT_APPLICATION_ID).strip()
        or DEFAULT_APPLICATION_ID
    )
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+", raw_app_id):
        raise BuildConfigurationError(f"Invalid Android applicationId: {raw_app_id!r}")
    application_id = raw_app_id

    site_pkg = resolve_build_site_packages(repo_root)

    work_dir = repo_root / "build" / "android_native_apk"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    py_stage = work_dir / "py_stage"
    gradle_dir = work_dir / "gradle_project"
    app_dir = gradle_dir / "app"
    main_dir = app_dir / "src" / "main"
    jni_libs_root = main_dir / "jniLibs"
    assets_dir = main_dir / "assets"
    libs_jar_dir = app_dir / "libs"
    java_dir = main_dir / "java" / Path(*ANDROID_NAMESPACE.split("."))
    res_drawable = main_dir / "res" / "drawable"
    res_values = main_dir / "res" / "values"
    res_xml = main_dir / "res" / "xml"
    res_mipmap = main_dir / "res" / "mipmap-xxxhdpi"

    for directory in (
        py_stage,
        jni_libs_root,
        assets_dir,
        libs_jar_dir,
        java_dir,
        res_drawable,
        res_values,
        res_xml,
        res_mipmap,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    # PDF runtime staging is decided before any package zip is written.
    pdf_stages: dict[str, PdfRuntimeStage] = {}
    if pdf_runtime == "disabled":
        reason = "PDF runtime disabled by --pdf-runtime disabled (no PDF packages staged)"
        pdf_stages = {
            abi: PdfRuntimeStage(enabled=False, reason=reason) for abi in resolved_abis
        }
    else:
        stage_mode = "required" if pdf_runtime == "required" else "auto"
        for abi in resolved_abis:
            pdf_stages[abi] = stage_pdf_runtime(
                site_pkg,
                abi,
                mode=stage_mode,
                native_dir=pdf_native_dir,
                cache_dir=cache_dir,
                extract_dir=work_dir / "pdf_native" / abi,
            )
        if pdf_runtime == "auto" and any(
            not stage.enabled for stage in pdf_stages.values()
        ):
            reasons = list(
                dict.fromkeys(
                    stage.reason or "PDF runtime unavailable"
                    for stage in pdf_stages.values()
                    if not stage.enabled
                )
            )
            combined = "; ".join(reasons)
            pdf_stages = {
                abi: PdfRuntimeStage(enabled=False, reason=combined)
                for abi in resolved_abis
            }
    pdf_enabled = bool(pdf_stages) and all(stage.enabled for stage in pdf_stages.values())
    first_pdf_stage = next(iter(pdf_stages.values()))
    pdf_versions = dict(first_pdf_stage.versions) if pdf_enabled else {}
    pdf_pure_file_count = (
        len(first_pdf_stage.pure_files) if pdf_enabled else 0
    )
    pdf_disable_reason = None
    if not pdf_enabled:
        pdf_disable_reason = next(
            (stage.reason for stage in pdf_stages.values() if stage.reason), None
        )

    jdk_home = find_jdk_home()
    cmake_exe, ninja_exe = find_cmake_and_ninja(sdk_root)
    gradle_bat = find_gradle_bat()
    build_tools = find_build_tools(sdk_root)

    chaquopy_stdlib = ensure_cached_file(
        cache_dir,
        f"target-{PYTHON_VERSION}-{CHAQUOPY_BUILD}-stdlib.zip",
        chaquopy_stdlib_url(),
    )
    ext_manifest: dict[str, str] = {}
    qt_entries: list[tuple[str, list[str], list[str]]] = []
    bundled_libs = [
        "libsqlite3_python.so",
        "libcrypto_python.so",
        "libssl_python.so",
        "libpython3.14.so",
        "libpython3.so",
        "libshiboken6.abi3.so",
        "libpyside6.abi3.so",
    ]
    pdf_native_manifest: dict[str, list[dict[str, object]]] = {}
    py_inc = py_stage / "include" / "python3.14"

    for index, abi in enumerate(resolved_abis):
        jni_libs = jni_libs_root / abi
        jni_libs.mkdir(parents=True, exist_ok=True)
        target_abi = ABI_CHAQUOPY[abi]

        pyside_url = pyside_wheel_url(abi)
        shiboken_url = shiboken_wheel_url(abi)
        pyside_whl = ensure_cached_file(
            cache_dir, pyside_url.rsplit("/", 1)[-1], pyside_url
        )
        shiboken_whl = ensure_cached_file(
            cache_dir, shiboken_url.rsplit("/", 1)[-1], shiboken_url
        )
        chaquopy_target = ensure_cached_file(
            cache_dir,
            f"target-{PYTHON_VERSION}-{CHAQUOPY_BUILD}-{target_abi}.zip",
            chaquopy_target_url(abi),
        )
        jnius_whl = resolve_pyjnius_wheel(cache_dir, abi)

        # 1. Extract Chaquopy headers + runtime .so for this ABI
        with zipfile.ZipFile(chaquopy_target) as czf:
            for member in czf.namelist():
                if member.startswith(("include/", f"jniLibs/{target_abi}/")):
                    czf.extract(member, py_stage)

            py_lib = py_stage / "jniLibs" / target_abi / "libpython3.14.so"
            if not py_lib.is_file():
                raise BuildConfigurationError(
                    f"Chaquopy target archive is missing {py_lib.name} for {abi}"
                )
            if not py_inc.is_dir():
                raise BuildConfigurationError(
                    f"Chaquopy target archive is missing Python headers for {abi}"
                )
            for src_so in (py_stage / "jniLibs" / target_abi).glob("*.so"):
                shutil.copy2(src_so, jni_libs / src_so.name)

            for member in sorted(czf.namelist()):
                if member.startswith(f"lib-dynload/{target_abi}/") and member.endswith(
                    ".so"
                ):
                    base = Path(member).name
                    mod_name = base.split(".", 1)[0]
                    renamed = f"libpydyn_{mod_name}.so"
                    (jni_libs / renamed).write_bytes(czf.read(member))
                    ext_manifest[mod_name] = renamed

        # 2. Extract NDK libc++_shared.so for this ABI
        triples = {
            "arm64-v8a": "aarch64-linux-android",
            "x86_64": "x86_64-linux-android",
        }
        libcpp = (
            ndk_dir
            / "toolchains"
            / "llvm"
            / "prebuilt"
            / "windows-x86_64"
            / "sysroot"
            / "usr"
            / "lib"
            / triples[abi]
            / "libc++_shared.so"
        )
        if not libcpp.is_file():
            raise BuildConfigurationError(f"NDK libc++_shared.so not found for {abi}: {libcpp}")
        shutil.copy2(libcpp, jni_libs / "libc++_shared.so")

        # 3. Extract Shiboken6 + PySide6 native libraries, Qt libs, plugins, JARs and shims
        with zipfile.ZipFile(shiboken_whl) as szf, zipfile.ZipFile(pyside_whl) as pzf:
            shutil.copy2(
                szf.extract("shiboken6/libshiboken6.abi3.so", py_stage),
                jni_libs / "libshiboken6.abi3.so",
            )
            shutil.copy2(
                pzf.extract("PySide6/libpyside6.abi3.so", py_stage),
                jni_libs / "libpyside6.abi3.so",
            )

            qt_lib_files = scan_transitive_qt_libs(pzf, qt_root_libs(abi))
            if not qt_lib_files:
                raise BuildConfigurationError(
                    f"No Qt6 libraries resolved from the PySide6 wheel for {abi}"
                )
            core_qt = tuple(
                f"{name}_{abi}.so"
                for name in ("libQt6Core", "libQt6Gui", "libQt6Widgets")
            )
            ordered_qt = (
                ["libc++_shared.so"]
                + [name for name in core_qt if name in qt_lib_files]
                + [name for name in qt_lib_files if name not in core_qt]
            )
            for libname in qt_lib_files:
                (jni_libs / libname).write_bytes(pzf.read(f"PySide6/Qt/lib/{libname}"))

            for plugin_arc in qt_plugins(abi):
                if plugin_arc in pzf.namelist():
                    (jni_libs / Path(plugin_arc).name).write_bytes(pzf.read(plugin_arc))

            for jar_arc in QT_JARS:
                if jar_arc in pzf.namelist():
                    dest_jar = libs_jar_dir / Path(jar_arc).name
                    if not dest_jar.exists():
                        dest_jar.write_bytes(pzf.read(jar_arc))

            for mod_name, arc in PYSIDE_EXTENSION_MODULES:
                source_zf = szf if arc.startswith("shiboken6/") else pzf
                renamed = f"libpyext_{mod_name.replace('.', '_')}.so"
                (jni_libs / renamed).write_bytes(source_zf.read(arc))
                ext_manifest[mod_name] = renamed

            ext_manifest[PYJNIUS_NATIVE_MODULE] = extract_pyjnius_native(
                jnius_whl, abi, jni_libs
            )

            if index == 0:
                with zipfile.ZipFile(jnius_whl) as jzf:
                    package_pyside_py_zip(
                        szf,
                        pzf,
                        assets_dir / "pyside_py.zip",
                        site_packages_dir=site_pkg,
                        pdf_stage=first_pdf_stage,
                        include_pdf_packages=False,
                        jnius_zf=jzf,
                    )
        qt_entries.append((abi, ordered_qt, bundled_libs))

        # 4. Compile the thin native bootstrap for this ABI
        native_main_so = compile_native_bootstrap(
            repo_root=repo_root,
            cmake_exe=cmake_exe,
            ninja_exe=ninja_exe,
            ndk_dir=ndk_dir,
            py_include_dir=py_inc,
            py_library=py_lib,
            build_dir=work_dir,
            abi=abi,
        )
        shutil.copy2(native_main_so, jni_libs / native_main_so.name)

        # 5. Stage PDF native extension modules for this ABI when enabled
        if pdf_enabled:
            stage = pdf_stages[abi]
            native_entries: list[dict[str, object]] = []
            for module, source_so in stage.native_modules:
                renamed = f"libpyext_{module.replace('.', '_')}.so"
                dest_so = jni_libs / renamed
                shutil.copy2(source_so, dest_so)
                ext_manifest[module] = renamed
                native_entries.append(
                    {
                        "module": module,
                        "lib": renamed,
                        "bytes": dest_so.stat().st_size,
                    }
                )
            pdf_native_manifest[abi] = native_entries

    # 6. Stage assets, legal payload, PDF runtime manifest and build stamp
    shutil.copy2(chaquopy_stdlib, assets_dir / "python_stdlib.zip")
    stage_legal_assets(repo_root, assets_dir, ndk_dir=ndk_dir)
    package_solidwriting_zip(
        repo_root,
        assets_dir / "solidwriting_app.zip",
        extra_legal_dir=assets_dir / "legal",
    )
    shutil.copy2(
        repo_root / "packaging" / "android" / "windows_native" / "bootstrap_android.py",
        assets_dir / "bootstrap_android.py",
    )
    (assets_dir / "ext_manifest.json").write_text(
        json.dumps(ext_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    pdf_runtime_manifest = {
        "enabled": pdf_enabled,
        "mode": pdf_runtime,
        "abis": list(resolved_abis),
        "packages": pdf_versions,
        "pure_files": pdf_pure_file_count,
        "native_modules": pdf_native_manifest,
        "reason": pdf_disable_reason,
    }
    (assets_dir / "pdf_runtime.json").write_text(
        json.dumps(pdf_runtime_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    stamp_candidates = (
        assets_dir / "solidwriting_app.zip",
        assets_dir / "pyside_py.zip",
        assets_dir / "python_stdlib.zip",
        assets_dir / "bootstrap_android.py",
        assets_dir / "ext_manifest.json",
        assets_dir / "pdf_runtime.json",
        assets_dir / "legal" / "MANIFEST.json",
    )
    stamp_hash = hashlib.sha256()
    for stamp_file in stamp_candidates:
        stamp_hash.update(stamp_file.read_bytes())
        stamp_hash.update(b"\0")
    (assets_dir / "build_stamp.txt").write_text(
        stamp_hash.hexdigest()[:16] + "\n", encoding="utf-8"
    )

    # 7. Write Gradle files, Manifest, backup rules, libs.xml, icon and Activity
    (res_values / "libs.xml").write_text(
        generate_libs_xml_for_abis(qt_entries), encoding="utf-8"
    )
    (res_drawable / "splash_background.xml").write_text(
        generate_splash_xml(), encoding="utf-8"
    )
    (res_drawable / "splash_icon.xml").write_text(
        generate_splash_icon_xml(), encoding="utf-8"
    )
    (res_values / "styles.xml").write_text(generate_styles_xml(), encoding="utf-8")
    res_values_v31 = main_dir / "res" / "values-v31"
    res_values_v31.mkdir(parents=True, exist_ok=True)
    (res_values_v31 / "styles.xml").write_text(
        generate_styles_v31_xml(), encoding="utf-8"
    )
    (res_xml / "data_extraction_rules.xml").write_text(
        generate_data_extraction_rules_xml(), encoding="utf-8"
    )
    (res_xml / "backup_rules.xml").write_text(
        generate_backup_rules_xml(), encoding="utf-8"
    )
    (main_dir / "AndroidManifest.xml").write_text(
        generate_manifest_xml(
            repo_root / "packaging" / "android" / "AndroidManifest.xml",
            application_id=application_id,
            namespace=ANDROID_NAMESPACE,
            version_name=version_name,
            version_code=version_code,
        ),
        encoding="utf-8",
    )
    act_src = (
        repo_root
        / "packaging"
        / "android"
        / "windows_native"
        / "templates"
        / "SolidWritingActivity.java"
    )
    shutil.copy2(act_src, java_dir / "SolidWritingActivity.java")

    icon_src = repo_root / "solidwriting" / "assets" / "icon.png"
    if icon_src.is_file():
        shutil.copy2(icon_src, res_mipmap / "ic_launcher.png")

    (gradle_dir / "settings.gradle").write_text(
        """pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.PREFER_PROJECT)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = 'SolidWriting'
include ':app'
""",
        encoding="utf-8",
    )
    (gradle_dir / "build.gradle").write_text(
        generate_root_build_gradle(), encoding="utf-8"
    )
    wrapper_dir = gradle_dir / "gradle" / "wrapper"
    wrapper_dir.mkdir(parents=True, exist_ok=True)
    (wrapper_dir / "gradle-wrapper.properties").write_text(
        generate_gradle_wrapper_properties(), encoding="utf-8"
    )
    (gradle_dir / "gradle.properties").write_text(
        "org.gradle.jvmargs=-Xmx2048m\nandroid.nonTransitiveRClass=true\n",
        encoding="utf-8",
    )
    sdk_prop = str(sdk_root).replace("\\", "\\\\")
    (gradle_dir / "local.properties").write_text(f"sdk.dir={sdk_prop}\n", encoding="utf-8")
    (app_dir / "build.gradle").write_text(
        generate_app_build_gradle(
            application_id=application_id,
            namespace=ANDROID_NAMESPACE,
            version_name=version_name,
            version_code=version_code,
            compile_sdk=compile_sdk,
            target_sdk=target_sdk,
            min_sdk=min_sdk,
            ndk_version=ndk_dir.name,
            build_tools_version=build_tools.name,
            abis=resolved_abis,
        ),
        encoding="utf-8",
    )

    # 8. Invoke Gradle natively on Windows
    genv = os.environ.copy()
    genv["JAVA_HOME"] = str(jdk_home)
    genv["ANDROID_HOME"] = str(sdk_root)
    genv["ANDROID_SDK_ROOT"] = str(sdk_root)
    genv["ANDROID_NDK_HOME"] = str(ndk_dir)
    if variant == "release":
        assert release_signing is not None
        genv["SOLIDWRITING_ANDROID_KEYSTORE"] = str(release_signing.keystore)
        genv["SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD"] = release_signing.store_password
        genv["SOLIDWRITING_ANDROID_KEY_ALIAS"] = release_signing.key_alias
        genv["SOLIDWRITING_ANDROID_KEY_PASSWORD"] = release_signing.key_password
        gradle_task = "bundleRelease"
    else:
        gradle_task = "assembleDebug"
    subprocess.run(
        [str(gradle_bat), gradle_task, "--no-daemon"],
        env=genv,
        cwd=gradle_dir,
        check=True,
    )

    if variant == "release":
        raw_aab = app_dir / "build" / "outputs" / "bundle" / "release" / "app-release.aab"
        if not raw_aab.is_file():
            raise FileNotFoundError(f"Gradle did not produce {raw_aab}")
        if out_apk.suffix.lower() != ".aab":
            raise BuildConfigurationError(
                f"Release output must be an .aab path, got {out_apk.name!r}"
            )
        out_apk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(raw_aab, out_apk)
        alias = release_signing.key_alias if release_signing else ""
        print(
            f"[AAB READY] {out_apk} ({out_apk.stat().st_size / (1024 * 1024):.1f} MB, "
            f"signed with upload keystore alias={alias})"
        )
        return out_apk

    raw_apk = app_dir / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
    if not raw_apk.is_file():
        raise FileNotFoundError(f"Gradle did not produce {raw_apk}")

    # 9. 16 KiB zipalign + debug-only signing for the local test-copy APK
    ks = Path(os.environ["USERPROFILE"]) / ".android" / "debug.keystore"
    if not ks.is_file():
        ks.parent.mkdir(parents=True, exist_ok=True)
        keytool = jdk_home / "bin" / "keytool.exe"
        subprocess.run(
            [
                str(keytool),
                "-genkeypair",
                "-v",
                "-keystore",
                str(ks),
                "-storepass",
                "android",
                "-alias",
                "androiddebugkey",
                "-keypass",
                "android",
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "10000",
                "-dname",
                "CN=Android Debug,O=Android,C=US",
            ],
            check=True,
        )

    out_apk.parent.mkdir(parents=True, exist_ok=True)
    aligned_tmp = out_apk.with_suffix(".aligned.apk")
    subprocess.run(
        [
            str(build_tools / "zipalign.exe"),
            "-f",
            "-P",
            "16",
            "4",
            str(raw_apk),
            str(aligned_tmp),
        ],
        check=True,
    )
    subprocess.run(
        [
            str(build_tools / "apksigner.bat"),
            "sign",
            "--ks",
            str(ks),
            "--ks-pass",
            "pass:android",
            "--key-pass",
            "pass:android",
            "--out",
            str(out_apk),
            str(aligned_tmp),
        ],
        env=genv,
        check=True,
    )
    aligned_tmp.unlink(missing_ok=True)
    print(f"[APK READY] {out_apk} ({out_apk.stat().st_size / (1024 * 1024):.1f} MB)")

    if install_adb:
        adb = sdk_root / "platform-tools" / "adb.exe"
        subprocess.run([str(adb), "install", "-r", str(out_apk)], check=True)
        if launch:
            component = f"{application_id}/{ANDROID_NAMESPACE}.SolidWritingActivity"
            subprocess.run([str(adb), "shell", "am", "force-stop", application_id], check=False)
            subprocess.run(
                [str(adb), "shell", "am", "start", "-n", component],
                check=True,
            )
    return out_apk


def _parse_abis(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return normalize_abis(None)
    parts = [part.strip() for part in re.split(r"[,\s]+", raw) if part.strip()]
    return normalize_abis(parts) if parts else normalize_abis(None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build SolidWriting Android APK/AAB natively on Windows."
    )
    parser.add_argument("--sdk", default=None, help="Android SDK root path")
    parser.add_argument("--ndk", default=DEFAULT_NDK_VERSION, help="Android NDK version folder")
    parser.add_argument(
        "--cache-dir",
        default=os.path.join(os.environ.get("LOCALAPPDATA", "."), "SolidWritingAndroidCache"),
        help="Cache directory for PySide6/Chaquopy artifacts",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Output path (default: dist/SolidWriting-android-<abi>-debug.apk or release .aab)",
    )
    parser.add_argument(
        "--abis",
        "--abi",
        dest="abis",
        default="arm64-v8a,x86_64",
        help="Comma-separated ABI list (buildable: arm64-v8a, x86_64; default: both)",
    )
    parser.add_argument(
        "--pdf-runtime",
        choices=PDF_RUNTIME_MODES,
        default="required",
        help="PDF stack staging: required (fail if missing), auto (disable if missing), disabled",
    )
    parser.add_argument(
        "--pdf-native-dir",
        default=None,
        help=(
            "Directory containing extracted Android native extensions "
            "PIL/_imaging*.so, PIL/_webp*.so and uharfbuzz/_harfbuzz*.so "
            "(produce them with packaging/android/pdf_native/build_pdf_native_android.py)"
        ),
    )
    parser.add_argument("--release", action="store_true", help="Build signed release AAB")
    parser.add_argument("--compile-sdk", type=int, default=DEFAULT_COMPILE_SDK)
    parser.add_argument("--target-sdk", type=int, default=DEFAULT_TARGET_SDK)
    parser.add_argument("--min-sdk", type=int, default=DEFAULT_MIN_SDK)
    parser.add_argument("--build-number", type=int, default=0)
    parser.add_argument("--install", action="store_true", help="Install debug APK via ADB")
    parser.add_argument("--launch", action="store_true", help="Launch debug APK via ADB")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[3]
    try:
        variant = "release" if args.release else "debug"
        if variant == "release":
            resolve_release_signing(os.environ)
        abis = _parse_abis(args.abis)
        sdk_root = find_sdk_root(args.sdk)
        ndk_dir = find_ndk_dir(sdk_root, args.ndk)
        version_name = read_repo_version(repo_root)
        if args.out:
            out_path = Path(args.out)
        elif variant == "release":
            out_path = repo_root / "dist" / f"SolidWriting-{version_name}-android-release.aab"
        else:
            abi_tag = ",".join(abis).replace(",", "-")
            out_path = repo_root / "dist" / f"SolidWriting-android-{abi_tag}-debug.apk"
        build_apk(
            repo_root=repo_root,
            cache_dir=Path(args.cache_dir),
            sdk_root=sdk_root,
            ndk_dir=ndk_dir,
            out_apk=out_path,
            install_adb=args.install,
            launch=args.launch,
            variant=variant,
            abis=abis,
            pdf_runtime=args.pdf_runtime,
            pdf_native_dir=Path(args.pdf_native_dir) if args.pdf_native_dir else None,
            compile_sdk=args.compile_sdk,
            target_sdk=args.target_sdk,
            min_sdk=args.min_sdk,
            build_number=args.build_number,
        )
    except BuildConfigurationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
