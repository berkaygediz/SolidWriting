# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Validate legal files, third-party notices, fonts and dependency licenses.

The checker is read-only and deterministic. It validates the repository root by
default and accepts additional assembled distribution-tree roots with ``--tree``.
A source tree that has not staged the six root legal files is expected to report
them as missing until an actual distribution tree is assembled. It never imports
project code or requires Qt; only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

LEGAL_ROOT_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
)
REQUIRED_LEGAL_FILES = LEGAL_ROOT_FILES
OFFICIAL_COPYRIGHT = "Copyright 2026 Berkay Gediz and SolidWriting contributors"
OFFICIAL_AUTHOR = "Berkay Gediz and SolidWriting contributors"
EXPECTED_TTF_COUNT = 29
EXPECTED_FONT_LICENSE_COUNT = 11

# Production dependency metadata must not pull AGPL or removed PDF engines.
# ``pymupdf`` is allowed in the development extra only.
_BANNED_PRODUCTION = frozenset(
    {
        "fpdf2",
        "fpdf",
        "pymupdf",
        "fitz",
        "pymupdf4llm",
        "pymupdf-layout",
    }
)
_BANNED_EVERYWHERE = frozenset({"fpdf2", "fpdf"})

_NOTICE_COMPONENT_GROUPS: tuple[tuple[str, tuple[tuple[str, re.Pattern[str]], ...]], ...] = (
    (
        "Qt/PySide6 LGPL",
        (
            ("PySide6", re.compile(r"\bPySide6\b", re.IGNORECASE)),
            ("LGPL", re.compile(r"\bLGPL\b", re.IGNORECASE)),
        ),
    ),
    (
        "CPython/PSF",
        (
            (
                "CPython or Python Software Foundation",
                re.compile(
                    r"\bCPython\b|Python Software Foundation",
                    re.IGNORECASE,
                ),
            ),
        ),
    ),
    ("OpenSSL", (("OpenSSL", re.compile(r"\bOpenSSL\b", re.IGNORECASE)),)),
    ("libffi", (("libffi", re.compile(r"\blibffi\b", re.IGNORECASE)),)),
    (
        "SIL Open Font License",
        (
            (
                "SIL Open Font License",
                re.compile(r"SIL Open Font License|\bOFL\b", re.IGNORECASE),
            ),
        ),
    ),
    ("Source Sans 3", (("Source Sans 3", re.compile(r"Source Sans 3", re.IGNORECASE)),)),
    ("Source Serif 4", (("Source Serif 4", re.compile(r"Source Serif 4", re.IGNORECASE)),)),
    ("Inter", (("Inter", re.compile(r"\bInter\b", re.IGNORECASE)),)),
    (
        "JetBrains Mono",
        (("JetBrains Mono", re.compile(r"JetBrains Mono", re.IGNORECASE)),),
    ),
    (
        "Bootstrap Icons MIT",
        (
            ("Bootstrap Icons", re.compile(r"Bootstrap Icons", re.IGNORECASE)),
            ("MIT", re.compile(r"\bMIT\b", re.IGNORECASE)),
        ),
    ),
    (
        "ReportLab",
        (
            ("reportlab", re.compile(r"\breportlab\b", re.IGNORECASE)),
            ("BSD-style", re.compile(r"\bBSD\b", re.IGNORECASE)),
        ),
    ),
    (
        "ReportLab embedded Vera/DarkGarden fonts",
        (
            ("Bitstream Vera", re.compile(r"Bitstream Vera|\bVera\b", re.IGNORECASE)),
            ("DarkGarden", re.compile(r"\bDarkGarden\b", re.IGNORECASE)),
        ),
    ),
    (
        "uharfbuzz Apache",
        (
            ("uharfbuzz", re.compile(r"\buharfbuzz\b", re.IGNORECASE)),
            ("Apache", re.compile(r"\bApache\b", re.IGNORECASE)),
        ),
    ),
    ("Pillow", (("Pillow", re.compile(r"\bPillow\b", re.IGNORECASE)),)),
    ("fontTools", (("fontTools", re.compile(r"\bfontTools\b", re.IGNORECASE)),)),
)

_BANNED_SOURCE_RE = re.compile(
    r"\b(?:fpdf2?|fitz|pymupdf|SW_PDF_BACKEND)\b",
    re.IGNORECASE,
)
_BANNED_SETUP_RE = re.compile(
    r"\b(?:fpdf2?|fitz|pymupdf|pymupdf4llm|pymupdf-layout|agpl)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    path: str
    message: str
    line: int = 0

    def format(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: [{self.code}] {self.message}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "line": self.line,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class LicenseReport:
    root: Path
    ttf_count: int
    font_license_count: int
    issues: tuple[Issue, ...]
    trees_checked: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.issues

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "root": str(self.root),
            "ttf_count": self.ttf_count,
            "font_license_count": self.font_license_count,
            "trees_checked": list(self.trees_checked),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def _relative(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _add(issues: list[Issue], code: str, path: str, message: str, line: int = 0) -> None:
    issues.append(Issue(code=code, path=path, message=message, line=line))


def find_fonts_dir(root: Path) -> Path | None:
    """Return the bundled font directory under ``root``, if one exists."""
    candidates = (
        root / "solidwriting" / "assets" / "fonts",
        root / "solidwriting" / "formats" / "pdf" / "fonts",
        root / "_internal" / "solidwriting" / "assets" / "fonts",
        root / "assets" / "fonts",
        root / "fonts",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    skip_parts = {".git", ".venv", "venv", "__pycache__", "node_modules", "docs"}
    found: list[Path] = []
    for path in sorted(root.rglob("fonts")):
        if not path.is_dir():
            continue
        if any(part in skip_parts for part in path.relative_to(root).parts):
            continue
        if any(item.suffix.lower() == ".ttf" for item in path.iterdir() if item.is_file()):
            found.append(path)
    return found[0] if found else None


def _font_license_files(fonts_dir: Path) -> list[Path]:
    return sorted(
        item
        for item in fonts_dir.iterdir()
        if item.is_file()
        and item.suffix.lower() == ".txt"
        and "license" in item.name.lower()
    )


def _license_family(name: str) -> str:
    lower = name.lower()
    for marker in ("-license.txt", "_license.txt", " license.txt"):
        if lower.endswith(marker):
            return name[: -len(marker)]
    return Path(name).stem


def _check_fonts(
    root: Path,
    fonts_dir: Path,
    issues: list[Issue],
    *,
    expected_ttf: int,
    expected_licenses: int,
) -> tuple[int, int]:
    ttf_files = sorted(
        item
        for item in fonts_dir.iterdir()
        if item.is_file() and item.suffix.lower() == ".ttf"
    )
    license_files = _font_license_files(fonts_dir)
    ttf_count = len(ttf_files)
    license_count = len(license_files)
    fonts_rel = _relative(root, fonts_dir)

    if ttf_count != expected_ttf:
        _add(
            issues,
            "font-count",
            fonts_rel,
            f"expected {expected_ttf} bundled TTF files, found {ttf_count}",
        )
    if license_count != expected_licenses:
        _add(
            issues,
            "font-license-count",
            fonts_rel,
            "expected "
            f"{expected_licenses} bundled font license files, found {license_count}",
        )

    ttf_names = [item.name.lower() for item in ttf_files]
    for license_file in license_files:
        if not license_file.is_file() or license_file.stat().st_size == 0:
            _add(
                issues,
                "empty-font-license",
                _relative(root, license_file),
                "bundled font license file is empty",
            )
        family = _license_family(license_file.name)
        lower = license_file.name.lower()
        if not any(
            marker in lower
            for marker in ("-license.txt", "_license.txt", " license.txt")
        ):
            continue
        prefix = family.lower()
        if prefix and not any(name.startswith(prefix) for name in ttf_names):
            _add(
                issues,
                "orphan-font-license",
                _relative(root, license_file),
                f"font license {license_file.name!r} has no matching TTF family",
            )
    return ttf_count, license_count


def _check_notices(root: Path, issues: list[Issue]) -> None:
    notices_path = root / "THIRD_PARTY_NOTICES.md"
    if not notices_path.is_file():
        return
    notices_rel = _relative(root, notices_path)
    text = notices_path.read_text(encoding="utf-8", errors="ignore")
    for component, tokens in _NOTICE_COMPONENT_GROUPS:
        missing = [label for label, pattern in tokens if pattern.search(text) is None]
        if missing:
            _add(
                issues,
                "missing-notice-component",
                notices_rel,
                f"{component}: missing notice record for {', '.join(missing)}",
            )


def _check_legal_files(root: Path, issues: list[Issue]) -> None:
    for filename in LEGAL_ROOT_FILES:
        path = root / filename
        rel = _relative(root, path)
        if not path.is_file():
            _add(issues, "missing-legal-file", rel, f"required legal file {filename!r} is missing")
            continue
        if path.read_text(encoding="utf-8", errors="ignore").strip() == "":
            _add(issues, "empty-legal-file", rel, f"required legal file {filename!r} is empty")

    license_path = root / "LICENSE"
    if license_path.is_file():
        license_text = license_path.read_text(encoding="utf-8", errors="ignore")
        if "Apache License" not in license_text:
            _add(
                issues,
                "invalid-license",
                _relative(root, license_path),
                "LICENSE does not contain the Apache License text",
            )

    notice_path = root / "NOTICE"
    if notice_path.is_file():
        notice_text = notice_path.read_text(encoding="utf-8", errors="ignore")
        if OFFICIAL_COPYRIGHT not in notice_text:
            _add(
                issues,
                "missing-copyright",
                _relative(root, notice_path),
                f"required copyright line is missing: {OFFICIAL_COPYRIGHT!r}",
            )

    pyproject_path = root / "pyproject.toml"
    if pyproject_path.is_file():
        try:
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            _add(
                issues,
                "invalid-pyproject",
                _relative(root, pyproject_path),
                f"could not parse pyproject.toml: {exc}",
            )
        else:
            project = data.get("project")
            if isinstance(project, dict):
                authors = project.get("authors")
                if isinstance(authors, list):
                    names = [
                        str(item.get("name", ""))
                        for item in authors
                        if isinstance(item, dict)
                    ]
                    if not any(OFFICIAL_AUTHOR in name for name in names):
                        _add(
                            issues,
                            "missing-author",
                            _relative(root, pyproject_path),
                            f"project.authors must include {OFFICIAL_AUTHOR!r}",
                        )
                license_files = project.get("license-files")
                if isinstance(license_files, list):
                    listed = {str(item) for item in license_files}
                    for filename in LEGAL_ROOT_FILES:
                        if filename not in listed:
                            _add(
                                issues,
                                "pyproject-license-files-incomplete",
                                _relative(root, pyproject_path),
                                f"project.license-files is missing {filename!r}",
                            )
    _check_notices(root, issues)


def _requirement_name(requirement: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    if match is None:
        return requirement.strip().lower()
    return match.group(1).lower().replace("_", "-")


def _is_banned_requirement(name: str, *, development_extra: bool) -> bool:
    if name in _BANNED_EVERYWHERE:
        return True
    if development_extra and name in {"pymupdf", "fitz", "pymupdf4llm", "pymupdf-layout"}:
        return False
    if name in _BANNED_PRODUCTION:
        return True
    return "fpdf" in name or "pymupdf" in name or name == "fitz" or "agpl" in name


def _check_requirement_list(
    issues: list[Issue],
    *,
    pyproject_rel: str,
    context: str,
    requirements: Iterable[object],
    development_extra: bool,
) -> None:
    for raw in requirements:
        requirement = str(raw)
        name = _requirement_name(requirement)
        if _is_banned_requirement(name, development_extra=development_extra):
            _add(
                issues,
                "banned-dependency",
                pyproject_rel,
                f"{context} contains forbidden dependency {requirement!r}",
            )


def _check_dependencies(root: Path, issues: list[Issue]) -> None:
    pyproject_path = root / "pyproject.toml"
    if pyproject_path.is_file():
        pyproject_rel = _relative(root, pyproject_path)
        try:
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            data = {}
        project = data.get("project")
        if isinstance(project, dict):
            dependencies = project.get("dependencies")
            if isinstance(dependencies, list):
                _check_requirement_list(
                    issues,
                    pyproject_rel=pyproject_rel,
                    context="project.dependencies",
                    requirements=dependencies,
                    development_extra=False,
                )
            extras = project.get("optional-dependencies")
            if isinstance(extras, dict):
                for extra_name, requirements in sorted(extras.items()):
                    if not isinstance(requirements, list):
                        continue
                    _check_requirement_list(
                        issues,
                        pyproject_rel=pyproject_rel,
                        context=f"optional-dependencies.{extra_name}",
                        requirements=requirements,
                        development_extra=str(extra_name) == "dev",
                    )
        build_system = data.get("build-system")
        if isinstance(build_system, dict):
            requires = build_system.get("requires")
            if isinstance(requires, list):
                _check_requirement_list(
                    issues,
                    pyproject_rel=pyproject_rel,
                    context="build-system.requires",
                    requirements=requires,
                    development_extra=False,
                )

    setup_path = root / "setup.py"
    if setup_path.is_file():
        for number, line in enumerate(
            setup_path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        ):
            match = _BANNED_SETUP_RE.search(line)
            if match is not None:
                _add(
                    issues,
                    "banned-build-dependency",
                    _relative(root, setup_path),
                    f"forbidden dependency reference {match.group(0)!r}",
                    line=number,
                )

    source_root = root / "solidwriting"
    if source_root.is_dir():
        for path in sorted(source_root.rglob("*.py")):
            rel = _relative(root, path)
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for number, line in enumerate(lines, 1):
                match = _BANNED_SOURCE_RE.search(line)
                if match is not None:
                    _add(
                        issues,
                        "banned-source-reference",
                        rel,
                        f"forbidden PDF backend reference {match.group(0)!r}",
                        line=number,
                    )


def _check_tree(
    tree: Path,
    issues: list[Issue],
    *,
    expected_ttf: int,
    expected_license: int,
) -> None:
    if not tree.is_dir():
        _add(issues, "missing-tree", str(tree), "distribution tree directory does not exist")
        return
    _check_legal_files(tree, issues)
    fonts_dir = find_fonts_dir(tree)
    if fonts_dir is not None:
        _check_fonts(
            tree,
            fonts_dir,
            issues,
            expected_ttf=expected_ttf,
            expected_licenses=expected_license,
        )


def check_licenses(
    root: Path = REPO_ROOT,
    *,
    trees: Sequence[Path] = (),
    expected_ttf_count: int = EXPECTED_TTF_COUNT,
    expected_font_license_count: int = EXPECTED_FONT_LICENSE_COUNT,
) -> LicenseReport:
    """Run all license checks against ``root`` and optional distribution trees."""
    root = root.resolve()
    issues: list[Issue] = []
    if not root.is_dir():
        _add(issues, "missing-root", str(root), "repository root does not exist")
        return LicenseReport(root, 0, 0, tuple(issues))

    _check_legal_files(root, issues)
    _check_dependencies(root, issues)

    fonts_dir = find_fonts_dir(root)
    ttf_count = 0
    license_count = 0
    if fonts_dir is None:
        _add(
            issues,
            "missing-fonts-dir",
            "solidwriting/assets/fonts",
            "bundled font directory was not found",
        )
    else:
        ttf_count, license_count = _check_fonts(
            root,
            fonts_dir,
            issues,
            expected_ttf=expected_ttf_count,
            expected_licenses=expected_font_license_count,
        )

    trees_checked: list[str] = []
    for raw_tree in trees:
        tree = Path(raw_tree)
        if not tree.is_absolute():
            candidate = root / tree
            tree = candidate if candidate.exists() else tree
        tree = tree.resolve()
        trees_checked.append(str(tree))
        _check_tree(
            tree,
            issues,
            expected_ttf=expected_ttf_count,
            expected_license=expected_font_license_count,
        )

    ordered = tuple(
        sorted(issues, key=lambda item: (item.path, item.line, item.code, item.message))
    )
    return LicenseReport(
        root=root,
        ttf_count=ttf_count,
        font_license_count=license_count,
        issues=ordered,
        trees_checked=tuple(trees_checked),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository or tree root")
    parser.add_argument(
        "--tree",
        action="append",
        type=Path,
        default=[],
        help=(
            "additional assembled distribution-tree root to validate "
            "(repeatable; source trees may lack staged legal files)"
        ),
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    report = check_licenses(args.root, trees=tuple(args.tree))
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        print(
            "License check: "
            f"fonts {report.ttf_count}/{EXPECTED_TTF_COUNT} TTF, "
            f"{report.font_license_count}/{EXPECTED_FONT_LICENSE_COUNT} licenses"
        )
        for issue in report.issues:
            print(issue.format())
        if report.ok:
            print("License check passed.")
        else:
            print(f"License check failed: {len(report.issues)} issue(s).", file=sys.stderr)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
