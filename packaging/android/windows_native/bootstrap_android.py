# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android Python 3.14 runtime bootstrapper for native Windows PySide6 builds."""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import sys
import traceback
from pathlib import Path


class _LogTee:
    """Mirror stdout/stderr to both a persistent log file and Android logcat."""

    def __init__(self, orig, log_fp, logcat_fn=None, level: int = 4) -> None:
        self._orig = orig
        self._log_fp = log_fp
        self._logcat = logcat_fn
        self._level = level
        self._buf = ""

    def set_logcat(self, logcat_fn) -> None:
        self._logcat = logcat_fn

    def write(self, data: str) -> int:
        if self._orig is not None:
            try:
                self._orig.write(data)
            except Exception:
                pass
        if self._log_fp is not None:
            try:
                self._log_fp.write(data)
                self._log_fp.flush()
            except Exception:
                pass
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if self._logcat is not None and line:
                try:
                    self._logcat(self._level, b"SolidWritingPy", line.encode("utf-8", "replace"))
                except Exception:
                    pass
        return len(data)

    def flush(self) -> None:
        if self._orig is not None:
            try:
                self._orig.flush()
            except Exception:
                pass
        if self._log_fp is not None:
            try:
                self._log_fp.flush()
            except Exception:
                pass


class AndroidNativeExtFinder(importlib.abc.MetaPathFinder):
    """Resolve extension modules renamed to ``lib*.so`` inside ``nativeLibraryDir``."""

    def __init__(self, ext_map: dict[str, str]) -> None:
        self._ext_map = ext_map

    def find_spec(self, fullname: str, path=None, target=None):
        so_path = self._ext_map.get(fullname)
        if not so_path or not os.path.exists(so_path):
            return None
        loader = importlib.machinery.ExtensionFileLoader(fullname, so_path)
        return importlib.util.spec_from_file_location(fullname, so_path, loader=loader)


def _install_extension_finder(bundle_dir: Path, native_dir: Path) -> None:
    manifest_path = bundle_dir / "ext_manifest.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    resolved = {mod: str(native_dir / libname) for mod, libname in raw.items()}
    sys.meta_path.insert(0, AndroidNativeExtFinder(resolved))


def _attach_ctypes_bridges(native_dir: Path, stdout_tee: _LogTee, stderr_tee: _LogTee) -> None:
    import ctypes

    try:
        liblog = ctypes.CDLL("liblog.so")
        logcat_fn = liblog.__android_log_write
        logcat_fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p]
        logcat_fn.restype = ctypes.c_int
        stdout_tee.set_logcat(logcat_fn)
        stderr_tee.set_logcat(logcat_fn)
    except Exception as exc:
        print(f"[bootstrap] logcat hook warning: {exc}", file=sys.stderr)

    for libname in ("libshiboken6.abi3.so", "libpyside6.abi3.so"):
        candidate = native_dir / libname
        if candidate.exists():
            try:
                ctypes.CDLL(str(candidate), mode=ctypes.RTLD_GLOBAL)
            except OSError as exc:
                print(f"[bootstrap] preload {libname} warning: {exc}", file=sys.stderr)


def _run() -> int:
    import time

    t0 = time.monotonic()
    bundle_dir = Path(os.environ.get("SOLIDWRITING_BUNDLE_DIR", "/data/local/tmp"))
    native_dir = Path(os.environ.get("SOLIDWRITING_NATIVE_LIB_DIR", ""))
    log_fp = open(bundle_dir / "boot.log", "w", encoding="utf-8")
    stdout_tee = _LogTee(sys.__stdout__, log_fp, level=4)
    stderr_tee = _LogTee(sys.__stderr__, log_fp, level=6)
    sys.stdout = stdout_tee
    sys.stderr = stderr_tee

    _install_extension_finder(bundle_dir, native_dir)
    _attach_ctypes_bridges(native_dir, stdout_tee, stderr_tee)
    t_bridges = time.monotonic()

    print(f"[bootstrap] SolidWriting Python {sys.version.split()[0]} starting on {sys.platform}")
    print(f"[bootstrap] bundle_dir={bundle_dir} native_dir={native_dir}")
    print(f"[boot-timing] bridges_ms={(t_bridges - t0) * 1000:.1f}")

    argv: list[str] = []
    open_path = os.environ.get("SOLIDWRITING_OPEN_PATH", "").strip()
    if open_path:
        candidate = Path(open_path)
        allowed_raw = os.environ.get("SOLIDWRITING_STAGED_INTENT_DIR", "").strip()
        allowed = True
        if allowed_raw:
            try:
                allowed = candidate.resolve().is_relative_to(Path(allowed_raw).resolve())
            except OSError:
                allowed = False
        elif os.environ.get("ANDROID_ARGUMENT") or os.environ.get("ANDROID_ROOT"):
            allowed = False
        try:
            size = candidate.stat().st_size if candidate.is_file() else -1
        except OSError:
            size = -1
        if (
            allowed
            and 0 < size <= 64 * 1024 * 1024
            and candidate.suffix.lower()
            in {
                ".docx", ".docm", ".odt", ".ott", ".fodt", ".doc",
                ".rtf", ".md", ".markdown", ".html", ".htm", ".txt",
            }
        ):
            argv.append(str(candidate))
            print(f"[bootstrap] opening initial document: {candidate}")
        else:
            print(f"[bootstrap] ignoring unstaged or invalid initial document path: {open_path}")

    t_pre_import = time.monotonic()
    from solidwriting.__main__ import main as sw_main
    print(f"[boot-timing] import_main_ms={(time.monotonic() - t_pre_import) * 1000:.1f}")

    return int(sw_main(argv))


if __name__ == "__main__":
    rc = 1
    try:
        rc = _run()
    except BaseException:
        traceback.print_exc()
        rc = 1
    if rc != 0:
        raise SystemExit(rc)
