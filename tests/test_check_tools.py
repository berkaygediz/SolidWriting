# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unit tests for the repository license and hygiene tools."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from tools.check_hygiene import HygieneConfig, check_hygiene, write_baseline
from tools.check_hygiene import main as hygiene_main
from tools.check_licenses import OFFICIAL_COPYRIGHT, check_licenses
from tools.check_licenses import main as licenses_main
from tools.check_security import scan_paths as security_scan_paths


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _header(extra: str = "") -> str:
    return (
        "# SPDX-License-Identifier: Apache-2.0\n"
        f"# {OFFICIAL_COPYRIGHT}\n"
        f"{extra}"
    )


_NOTICES_TEXT_BASE = (
    "Qt PySide6 LGPL\n"
    "CPython Python Software Foundation\n"
    "OpenSSL\n"
    "libffi\n"
    "SIL Open Font License\n"
    "Source Sans 3\n"
    "Source Serif 4\n"
    "Inter\n"
    "JetBrains Mono\n"
    "Bootstrap Icons\n"
    "MIT License\n"
    "Permission is hereby granted, free of charge\n"
    "reportlab BSD\n"
    "uharfbuzz Apache License\n"
    "Pillow\n"
    "fontTools\n"
)


def _legal_tree(root: Path, *, include_darkgarden: bool = True) -> None:
    _write(root / "LICENSE", "Apache License\nVersion 2.0, January 2004\n")
    _write(root / "NOTICE", f"{OFFICIAL_COPYRIGHT}\n")
    notices = _NOTICES_TEXT_BASE
    if include_darkgarden:
        notices += "Bitstream Vera\nDarkGarden\n"
    _write(root / "THIRD_PARTY_NOTICES.md", notices)
    for name in ("COPYING", "COPYING.LESSER", "LICENSE.PYTHON"):
        _write(root / name, f"{name} text\n")
    _write(
        root / "pyproject.toml",
        "[project]\n"
        'name = "fixture"\n'
        'version = "1.0.0"\n'
        'license = "Apache-2.0"\n'
        'authors = [{name = "Berkay Gediz and SolidWriting contributors"}]\n'
        'license-files = ["LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", '
        '"COPYING", "COPYING.LESSER", "LICENSE.PYTHON"]\n'
        "dependencies = []\n"
        "[project.optional-dependencies]\n"
        'gui = ["PySide6-Essentials>=6.8"]\n'
        'pdf = ["reportlab>=5.1.0"]\n'
        'dev = ["pytest>=8", "pymupdf>=2.1"]\n'
        "[build-system]\n"
        'requires = ["setuptools>=68"]\n',
    )
    fonts = root / "solidwriting" / "assets" / "fonts"
    counts = [4, 4, 4, 4, 4, 4, 4, 4, 4, 1, 1, 1, 1, 1, 1]
    for index, count in enumerate(counts):
        family = f"Family{index}"
        _write(fonts / f"{family}-LICENSE.txt", "SIL Open Font License\n")
        for weight in range(count):
            _write(fonts / f"{family}-{weight}.ttf", "font")
    assert sum(counts) == 42
    assert len(counts) == 15


def test_check_licenses_valid_fixture_passes_and_reports_counts(
    tmp_path: Path, capsys: object
) -> None:
    _legal_tree(tmp_path)
    report = check_licenses(tmp_path)
    assert report.ok, [issue.format() for issue in report.issues]
    assert report.ttf_count == 42
    assert report.font_license_count == 15

    code = licenses_main(["--root", str(tmp_path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["ok"] is True
    assert payload["ttf_count"] == 42
    assert payload["font_license_count"] == 15
    assert payload["issues"] == []


def test_check_licenses_detects_missing_legal_and_copyright(tmp_path: Path) -> None:
    _legal_tree(tmp_path)
    (tmp_path / "COPYING").unlink()
    notice = tmp_path / "NOTICE"
    notice.write_text(
        notice.read_text(encoding="utf-8").replace(OFFICIAL_COPYRIGHT, "Other"),
        encoding="utf-8",
    )
    report = check_licenses(tmp_path)
    codes = {issue.code for issue in report.issues}
    assert {"missing-legal-file", "missing-copyright"} <= codes
    assert licenses_main(["--root", str(tmp_path)]) == 1


def test_check_licenses_detects_font_and_notice_gaps(tmp_path: Path) -> None:
    _legal_tree(tmp_path)
    fonts = tmp_path / "solidwriting" / "assets" / "fonts"
    next(fonts.glob("*.ttf")).unlink()
    next(fonts.glob("*-LICENSE.txt")).unlink()
    notices = tmp_path / "THIRD_PARTY_NOTICES.md"
    notices.write_text(
        notices.read_text(encoding="utf-8")
        .replace("Bitstream Vera", "removed")
        .replace("DarkGarden", "removed"),
        encoding="utf-8",
    )
    report = check_licenses(tmp_path)
    codes = {issue.code for issue in report.issues}
    assert {"font-count", "font-license-count", "missing-notice-component"} <= codes


def test_check_licenses_blocks_banned_dependencies_and_source_imports(
    tmp_path: Path,
) -> None:
    _legal_tree(tmp_path)
    pyproject = tmp_path / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    text = text.replace(
        'pdf = ["reportlab>=5.1.0"]',
        'pdf = ["reportlab>=5.1.0", "fpdf2>=2.7", "pymupdf>=2.1"]',
    )
    text = text.replace(
        'gui = ["PySide6-Essentials>=6.8"]',
        'gui = ["PySide6-Essentials>=6.8", "pymupdf>=2.1"]',
    )
    pyproject.write_text(text, encoding="utf-8")
    _write(
        tmp_path / "solidwriting" / "bad.py",
        "import fitz\nVALUE = 'SW_PDF_BACKEND'\n",
    )
    report = check_licenses(tmp_path)
    banned = [issue for issue in report.issues if issue.code == "banned-dependency"]
    source = [
        issue for issue in report.issues if issue.code == "banned-source-reference"
    ]
    assert len(banned) >= 3
    assert len(source) >= 2
    assert all(issue.path == "solidwriting/bad.py" for issue in source)


def test_check_licenses_validates_distribution_tree_arguments(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _legal_tree(root)
    tree = tmp_path / "dist"
    shutil.copytree(root, tree)
    (tree / "COPYING").unlink()
    report = check_licenses(root, trees=[tree])
    assert any(issue.code == "missing-legal-file" for issue in report.issues)
    assert report.trees_checked

    shutil.copy2(root / "COPYING", tree / "COPYING")
    fixed = check_licenses(root, trees=[tree])
    assert fixed.ok, [issue.format() for issue in fixed.issues]


def test_check_hygiene_clean_fixture_passes_with_json(
    tmp_path: Path, capsys: object
) -> None:
    _write(
        tmp_path / "solidwriting" / "clean.py",
        _header('"""Short module docstring."""\n\nvalue = 1\n'),
    )
    code = hygiene_main(["--root", str(tmp_path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["ok"] is True
    assert payload["files_scanned"] == 1
    assert payload["issues"] == []


def test_check_hygiene_detects_markers_personal_paths_and_comments(
    tmp_path: Path, capsys: object
) -> None:
    long_comment = "\n".join("# " + "comment line" for _ in range(16))
    long_docstring = (
        "def f():\n    \"\"\"\n"
        + "\n".join("    line" for _ in range(16))
        + "\n    \"\"\"\n"
    )
    dirty = "\n".join(
        [
            _header().rstrip("\n"),
            "# no " + "longer done",
            "value = '" + "a" * 160 + "'",
            long_comment,
            long_docstring,
            "",
        ]
    )
    _write(tmp_path / "solidwriting" / "dirty.py", dirty)
    code = hygiene_main(["--root", str(tmp_path), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    codes = {issue["code"] for issue in payload["issues"]}
    assert {
        "historical-narrative",
        "long-line",
        "long-comment",
        "long-docstring",
    } <= codes


def test_check_hygiene_thresholds_are_configurable(
    tmp_path: Path, capsys: object
) -> None:
    source = tmp_path / "solidwriting" / "threshold.py"
    comments = "\n".join("# note" for _ in range(5))
    _write(
        source,
        _header(comments + "\nvalue = '" + "b" * 60 + "'\n"),
    )
    assert check_hygiene(tmp_path).ok
    strict = check_hygiene(
        tmp_path,
        config=HygieneConfig(
            max_line_length=50,
            max_comment_lines=3,
            max_docstring_lines=3,
        ),
    )
    assert {"long-line", "long-comment"} <= {issue.code for issue in strict.issues}
    code = hygiene_main(
        [
            "--root",
            str(tmp_path),
            "--max-line-length",
            "50",
            "--max-comment-lines",
            "3",
            "--json",
        ]
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False  # type: ignore[attr-defined]


def test_check_hygiene_allows_single_line_desktop_mimetype(tmp_path: Path) -> None:
    desktop = tmp_path / "packaging" / "fixture.desktop"
    mimetypes = ";".join(
        f"application/vnd.example.format-{index}" for index in range(10)
    )
    _write(desktop, f"[Desktop Entry]\nMimeType={mimetypes};\n")
    assert not check_hygiene(tmp_path).issues

    _write(desktop, "[Desktop Entry]\nComment=" + "x" * 150 + "\n")
    issues = check_hygiene(tmp_path).issues
    assert [issue.code for issue in issues] == ["long-line"]


def test_check_hygiene_baseline_suppresses_known_issues_and_fails_on_new(
    tmp_path: Path, capsys: object
) -> None:
    source = tmp_path / "solidwriting" / "baseline_case.py"
    _write(source, _header("value = '" + "c" * 150 + "'\n"))
    initial = check_hygiene(tmp_path)
    assert not initial.ok
    baseline = tmp_path / "baseline.json"
    write_baseline(baseline, initial.issues)
    suppressed = check_hygiene(tmp_path, baseline_path=baseline)
    assert suppressed.ok
    assert suppressed.baselined_count == len(initial.issues)

    source.write_text(
        source.read_text(encoding="utf-8") + "# no " + "longer legacy" + "\n",
        encoding="utf-8",
    )
    current = check_hygiene(tmp_path, baseline_path=baseline)
    assert not current.ok
    assert any(issue.code == "historical-narrative" for issue in current.issues)
    assert not any(issue.code == "long-line" for issue in current.issues)
    code = hygiene_main(
        ["--root", str(tmp_path), "--baseline", str(baseline), "--json"]
    )
    assert code == 1
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["baselined"] >= 1


def test_check_hygiene_excludes_archive_generated_and_vendor(tmp_path: Path) -> None:
    foreign = "no " + "longer legacy"
    _write(tmp_path / "docs" / "archive" / "old.py", "# " + foreign + "\n")
    _write(tmp_path / "solidwriting" / "__pycache__" / "dirty.py", "# " + foreign + "\n")
    _write(tmp_path / "packaging" / "web" / "site" / "generated.py", "# " + foreign + "\n")
    _write(tmp_path / "packaging" / "web" / ".cache" / "cached.py", "# " + foreign + "\n")
    for rel in (
        "unified_libs/hyphenation/hyph_data.py",
        "unified_libs/unicode_text/_segdata.py",
        "unified_libs/textprep/_unicode/_segdata.py",
        "unified_libs/math/layout/stix_ink_data.py",
    ):
        _write(tmp_path / rel, "# " + foreign + "\n")
    _write(tmp_path / "solidwriting" / "clean.py", _header("value = 1\n"))
    report = check_hygiene(tmp_path)
    assert report.ok, [issue.format() for issue in report.issues]
    assert report.files_scanned == 1


def test_check_security_excludes_generated_web_and_unified_libs_paths(
    tmp_path: Path,
) -> None:
    bad = "value = eval('1')\n"
    _write(tmp_path / "solidwriting" / "clean.py", "value = 1\n")
    _write(tmp_path / "packaging" / "web" / "site" / "generated.py", bad)
    _write(tmp_path / "packaging" / "web" / ".cache" / "cached.py", bad)
    for rel in (
        "unified_libs/hyphenation/hyph_data.py",
        "unified_libs/unicode_text/_segdata.py",
        "unified_libs/textprep/_unicode/_segdata.py",
        "unified_libs/math/layout/stix_ink_data.py",
    ):
        _write(tmp_path / rel, bad)
    findings, files_scanned = security_scan_paths(
        tmp_path, ["solidwriting", "packaging", "unified_libs"]
    )
    assert findings == []
    assert files_scanned == 1


def test_check_hygiene_ignores_globs_and_inline_division(tmp_path: Path) -> None:
    clean = _header(
        '"""Handle sample documents and tests/*.py globs."""\n'
        "\n"
        "# half = cp // 2\n"
        "value = 1\n"
    )
    _write(tmp_path / "solidwriting" / "clean_slashes.py", clean)
    report = check_hygiene(tmp_path)
    assert report.ok, [issue.format() for issue in report.issues]


def test_check_hygiene_baseline_keeps_line_precision(tmp_path: Path) -> None:
    source = tmp_path / "solidwriting" / "line_case.py"
    _write(source, _header("value = '" + "c" * 150 + "'\n"))
    initial = check_hygiene(tmp_path)
    baseline = tmp_path / "baseline.json"
    write_baseline(baseline, initial.issues)
    assert check_hygiene(tmp_path, baseline_path=baseline).ok

    source.write_text(
        source.read_text(encoding="utf-8") + "other = '" + "d" * 150 + "'\n",
        encoding="utf-8",
    )
    current = check_hygiene(tmp_path, baseline_path=baseline)
    assert not current.ok
    assert [issue.code for issue in current.issues] == ["long-line"]


