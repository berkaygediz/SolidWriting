# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build a deterministic pure-Python core wheel for browser Pyodide/WASM.

The artifact is built as the separate ``solidwriting-web`` wheel and is
self-hosted on the site. Its version is derived from the root ``VERSION``
file; native extensions and development files are excluded and the six root
legal files are staged in dist-info/licenses.

The metadata declares ``Requires-Python: >=3.14``; Pyodide 314.0.8 ships
CPython 3.14.2, matching the shared desktop Python 3.14 runtime line.
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import importlib.util
import zipfile
from pathlib import Path

PACKAGE_NAME = "solidwriting-web"
DIST_NAME = "solidwriting_web"
PYODIDE_VERSION = "314.0.8"
PYODIDE_PYTHON_VERSION = "3.14.2"
MIN_PYTHON_VERSION = "3.14"
MIN_PYTHON_TUPLE = tuple(int(part) for part in MIN_PYTHON_VERSION.split("."))
PURE_PYTHON_SUBPACKAGES = (
    "formats",
    "model",
    "layout",
    "editor",
    "input",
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
    "ooxml/symbol_fonts.py",
    "ooxml/chart_writer.py",
    "ooxml/diagrams.py",
    "ooxml_crypto/_aes.py",
    "ooxml_crypto/_odt.py",
    "hyphenation/languages.py",
    "textprep/arabic.py",
)
TOP_LEVEL_MODULES = (
    "__init__.py",
    "resources.py",
    "diagnostics.py",
)
FONT_ASSET_PREFIX = "solidwriting/assets/fonts"
EXCLUDED_DIR_PARTS = frozenset({"tests", "benchmarks", "tools", "__pycache__"})
LEGAL_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
)
NATIVE_SUFFIXES = {".c", ".h", ".pyd", ".so", ".dll", ".dylib", ".o", ".a"}
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def read_project_version(repo_root: Path) -> str:
    version_file = repo_root / "VERSION"
    if not version_file.is_file():
        raise RuntimeError(f"missing root VERSION file: {version_file}")
    version = version_file.read_text(encoding="utf-8").strip()
    if not version:
        raise RuntimeError("root VERSION file is empty")
    return version


def _has_top_level_qt_import(path: Path) -> bool:
    source = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.startswith("PySide6") for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
            return True
    return False


def _check_python_compatibility_syntax(path: Path, display: str) -> None:
    source = path.read_text(encoding="utf-8")
    try:
        ast.parse(source, filename=display, feature_version=MIN_PYTHON_TUPLE)
    except SyntaxError as exc:
        raise RuntimeError(
            f"{display} is not valid Python {MIN_PYTHON_VERSION} syntax required by "
            f"Pyodide {PYODIDE_VERSION} (CPython {PYODIDE_PYTHON_VERSION}): {exc}"
        ) from exc


def collect_core_files(repo_root: Path) -> list[tuple[Path, str]]:
    """Collect pure-Python solidwriting core files, excluding solidwriting/ui."""
    pkg_root = repo_root / "solidwriting"
    collected: list[tuple[Path, str]] = []
    for name in TOP_LEVEL_MODULES:
        candidate = pkg_root / name
        if not candidate.is_file():
            raise RuntimeError(f"missing required core module: solidwriting/{name}")
        collected.append((candidate, f"solidwriting/{name}"))

    for sub in PURE_PYTHON_SUBPACKAGES:
        sub_dir = pkg_root / sub
        if not sub_dir.is_dir():
            continue
        for src in sorted(sub_dir.rglob("*")):
            if not src.is_file():
                continue
            rel_path = src.relative_to(pkg_root)
            rel = f"solidwriting/{rel_path.as_posix()}"
            if any(part in EXCLUDED_DIR_PARTS for part in rel_path.parts):
                continue
            if src.suffix in {".pyc", ".pyo"}:
                continue
            if src.suffix.lower() in NATIVE_SUFFIXES:
                continue
            if rel == "solidwriting/formats/pdf/custom_block_image.py":
                continue
            if src.suffix == ".py":
                if _has_top_level_qt_import(src):
                    raise RuntimeError(
                        f"Refusing to package top-level Qt import in WASM core: {rel}"
                    )
                _check_python_compatibility_syntax(src, rel)
            collected.append((src, rel))
    return collected


def collect_font_assets(repo_root: Path) -> list[tuple[Path, str]]:
    """Collect bundled font bytes and their license files for the PDF engine."""
    fonts_dir = repo_root / FONT_ASSET_PREFIX
    if not fonts_dir.is_dir():
        raise RuntimeError(f"missing bundled font directory: {fonts_dir}")
    assets: list[tuple[Path, str]] = []
    for src in sorted(fonts_dir.iterdir()):
        if not src.is_file():
            continue
        assets.append((src, f"{FONT_ASSET_PREFIX}/{src.name}"))
    if not any(arc.endswith(".ttf") for _, arc in assets):
        raise RuntimeError(f"no bundled font faces found in {fonts_dir}")
    if not any(arc.endswith("-LICENSE.txt") for _, arc in assets):
        raise RuntimeError(f"no bundled font licenses found in {fonts_dir}")
    return assets


def _validate_unified_libs_root(package_root: Path) -> None:
    missing = [
        rel
        for rel in REQUIRED_UNIFIED_LIBS_FILES
        if not (package_root / rel).is_file()
    ]
    if missing:
        raise RuntimeError(
            f"unified_libs package at {package_root} is missing required files: "
            + ", ".join(missing)
        )


def collect_unified_libs_files(repo_root: Path) -> list[tuple[Path, str]]:
    """Collect the pure-Python unified_libs package for the wheel."""
    candidate = repo_root.parent / "unified-libs" / "src" / "unified_libs"
    if candidate.is_dir():
        package_root = candidate
    else:
        spec = importlib.util.find_spec("unified_libs")
        if spec is None or not spec.submodule_search_locations:
            raise SystemExit("unified_libs package is not installed")
        package_root = Path(next(iter(spec.submodule_search_locations)))
    _validate_unified_libs_root(package_root)
    files: list[tuple[Path, str]] = []
    for item in sorted(package_root.rglob("*")):
        rel_parts = item.relative_to(package_root).parts
        if not item.is_file() or any(part in EXCLUDED_DIR_PARTS for part in rel_parts):
            continue
        if item.suffix in {".pyc", ".pyo"} or item.suffix in NATIVE_SUFFIXES:
            continue
        rel = item.relative_to(package_root).as_posix()
        if item.suffix == ".py":
            _check_python_compatibility_syntax(item, f"unified_libs/{rel}")
        files.append((item, f"unified_libs/{rel}"))
    return files


def _validate_solidwriting_imports(collected: list[tuple[Path, str]]) -> None:
    """Refuse to build when packaged modules import an unpackaged solidwriting module."""
    included_files = {arc for _, arc in collected}
    included_modules = {
        arc[:-3].replace("/", ".") for arc in included_files if arc.endswith(".py")
    }
    included_packages = {
        arc.rsplit("/", 1)[0].replace("/", ".")
        for arc in included_files
        if arc.endswith("/__init__.py")
    }
    included = included_modules | included_packages
    missing: set[str] = set()
    for src, arc in collected:
        if src.suffix != ".py":
            continue
        tree = ast.parse(src.read_text(encoding="utf-8"), filename=arc)
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("solidwriting."):
                    names.append(node.module.split(".")[0] + "." + node.module.split(".")[1])
                elif node.module == "solidwriting":
                    names.extend(f"solidwriting.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("solidwriting."):
                        parts = alias.name.split(".")
                        names.append(".".join(parts[:2]))
            for name in names:
                if name not in included:
                    missing.add(f"{arc} -> {name}")
    if missing:
        raise RuntimeError(
            "WASM core wheel is missing imported solidwriting modules: "
            + ", ".join(sorted(missing))
        )


def _zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 0
    info.external_attr = 0o644 << 16
    return info


def _record_line(arcname: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{arcname},sha256={digest},{len(data)}"


def build_core_wheel(repo_root: Path, output_dir: Path) -> Path:
    """Create ``solidwriting_web-<version>-py3-none-any.whl`` under ``output_dir``."""
    version = read_project_version(repo_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    wheel_name = f"{DIST_NAME}-{version}-py3-none-any.whl"
    wheel_path = output_dir / wheel_name
    dist_info = f"{DIST_NAME}-{version}.dist-info"

    legal_lines = [f"License-File: {dist_info}/licenses/{name}" for name in LEGAL_FILES]
    metadata_text = "\n".join(
        [
            "Metadata-Version: 2.4",
            f"Name: {PACKAGE_NAME}",
            f"Version: {version}",
            "Summary: Desktop and mobile word processor. Web edition.",
            "License-Expression: Apache-2.0",
            f"Requires-Python: >={MIN_PYTHON_VERSION}",
            "Provides-Extra: pdf",
            'Requires-Dist: reportlab>=5.1.3; extra == "pdf"',
            'Requires-Dist: fonttools>=4.69.1; extra == "pdf"',
            'Requires-Dist: pillow>=13.0.0; extra == "pdf"',
            'Requires-Dist: charset-normalizer>=3.5.3; extra == "pdf"',
            'Requires-Dist: uharfbuzz>=0.57.0; extra == "pdf"',
            *legal_lines,
            "",
        ]
    )
    wheel_text = "\n".join(
        [
            "Wheel-Version: 1.0",
            "Generator: solidwriting-web/build_wheel.py",
            "Root-Is-Purelib: true",
            "Tag: py3-none-any",
            "",
        ]
    )

    core_files = collect_core_files(repo_root)
    unified_files = collect_unified_libs_files(repo_root)
    _validate_solidwriting_imports(core_files)
    font_assets = collect_font_assets(repo_root)
    entries: dict[str, bytes] = {}
    for src, arcname in core_files:
        entries[arcname] = src.read_bytes()
    for src, arcname in unified_files:
        entries[arcname] = src.read_bytes()
    for src, arcname in font_assets:
        entries[arcname] = src.read_bytes()
    for legal_name in LEGAL_FILES:
        legal_path = repo_root / legal_name
        if not legal_path.is_file():
            raise RuntimeError(f"missing required legal file: {legal_name}")
        entries[f"{dist_info}/licenses/{legal_name}"] = legal_path.read_bytes()
    entries[f"{dist_info}/METADATA"] = metadata_text.encode("utf-8")
    entries[f"{dist_info}/WHEEL"] = wheel_text.encode("utf-8")

    records = [_record_line(arcname, entries[arcname]) for arcname in sorted(entries)]
    records.append(f"{dist_info}/RECORD,,")
    record_bytes = ("\n".join(records) + "\n").encode("utf-8")

    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(entries):
            zf.writestr(_zip_info(arcname), entries[arcname])
        zf.writestr(_zip_info(f"{dist_info}/RECORD"), record_bytes)

    return wheel_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build solidwriting-web WASM pure-Python wheel.")
    default_out = Path(__file__).resolve().parent / "dist"
    parser.add_argument("--output-dir", type=Path, default=default_out)
    args = parser.parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    out = build_core_wheel(repo_root, args.output_dir)
    print(f"Built WASM wheel: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
