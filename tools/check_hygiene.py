# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Check active source and tests for repository hygiene violations.

Rules cover long lines, long comment blocks, long docstrings, task-note
markers and a small historical-narrative phrase list. Thresholds are
configurable; a JSON baseline can suppress accepted issues while new
violations still fail the check.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
import tokenize
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_MAX_LINE_LENGTH = 120
DEFAULT_MAX_COMMENT_LINES = 12
DEFAULT_MAX_DOCSTRING_LINES = 12

OFFICIAL_COPYRIGHT = "Copyright 2026 Berkay Gediz and SolidWriting contributors"
OFFICIAL_AUTHOR = "Berkay Gediz and SolidWriting contributors"

EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".opencode",
        "node_modules",
        "build",
        "dist",
        ".eggs",
        "docs",
        "examples",
    }
)
EXCLUDED_PATH_PARTS = (
    ("docs", "archive"),
    ("tools", "fixtures"),
    ("packaging", "web", "site"),
    ("packaging", "web", ".cache"),
)
GENERATED_SKIP_PATHS = frozenset(
    {
        "unified_libs/hyphenation/hyph_data.py",
        "unified_libs/math/layout/stix_ink_data.py",
        "unified_libs/textprep/_unicode/_segdata.py",
        "unified_libs/unicode_text/_segdata.py",
    }
)
BINARY_SUFFIXES = frozenset(
    {
        ".7z",
        ".bin",
        ".bmp",
        ".bz2",
        ".class",
        ".dll",
        ".docx",
        ".eot",
        ".exe",
        ".gif",
        ".gz",
        ".ico",
        ".jpeg",
        ".jpg",
        ".odt",
        ".otf",
        ".pdf",
        ".png",
        ".pyc",
        ".pyd",
        ".so",
        ".sqlite",
        ".tar",
        ".ttf",
        ".webp",
        ".woff",
        ".woff2",
        ".xlsx",
        ".zip",
    }
)
SCAN_SUFFIXES = frozenset(
    {
        ".c",
        ".cfg",
        ".cmake",
        ".cpp",
        ".css",
        ".desktop",
        ".gradle",
        ".h",
        ".hpp",
        ".htm",
        ".html",
        ".ini",
        ".iss",
        ".java",
        ".js",
        ".json",
        ".plist",
        ".ps1",
        ".py",
        ".pyi",
        ".sh",
        ".spec",
        ".toml",
        ".ts",
        ".tsx",
        ".xml",
        ".yaml",
        ".yml",
    }
)


def _join(*parts: str) -> str:
    return "".join(parts)


_HISTORICAL_RE = re.compile(
    r"\b(?:no longer|used to|previously|formerly|retired|obsolete|port-era|"
    r"old implementation|now uses|phase\s+\d+|wave\s+\d+)\b",
    re.IGNORECASE,
)
_TODO_RE = re.compile(
    r"\b(?:" + _join("TO", "DO") + "|" + _join("FIX", "ME") + "|" + _join("X", "XX") + r")\b"
)


@dataclass(frozen=True, slots=True)
class HygieneIssue:
    code: str
    path: str
    line: int
    message: str
    match: str = ""

    def format(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        suffix = f" ({self.match})" if self.match else ""
        return f"{where}: [{self.code}] {self.message}{suffix}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "line": self.line,
            "message": self.message,
            "match": self.match,
        }

    @property
    def fingerprint(self) -> str:
        return f"{self.path}:{self.code}"


@dataclass(frozen=True, slots=True)
class HygieneConfig:
    max_line_length: int = DEFAULT_MAX_LINE_LENGTH
    max_comment_lines: int = DEFAULT_MAX_COMMENT_LINES
    max_docstring_lines: int = DEFAULT_MAX_DOCSTRING_LINES


@dataclass(frozen=True, slots=True)
class HygieneReport:
    root: Path
    files_scanned: int
    issues: tuple[HygieneIssue, ...]
    baselined_count: int = 0

    @property
    def ok(self) -> bool:
        return not self.issues

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "root": str(self.root),
            "files_scanned": self.files_scanned,
            "baselined": self.baselined_count,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def _relative(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_generated_or_excluded(relative_path: str) -> bool:
    normalized = relative_path.replace("\\", "/")
    if normalized in GENERATED_SKIP_PATHS:
        return True
    parts = normalized.split("/")
    if parts and parts[0] == "docs":
        return True
    for prefix in EXCLUDED_PATH_PARTS:
        if tuple(parts[: len(prefix)]) == prefix:
            return True
    return False


def _looks_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        with path.open("rb") as stream:
            sample = stream.read(2048)
    except OSError:
        return True
    return b"\x00" in sample


def _walk_files(base: Path, root: Path) -> Iterator[Path]:
    if base.is_file():
        yield base
        return
    if not base.is_dir():
        return
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts if path.is_relative_to(root) else path.parts
        if any(part in EXCLUDED_DIR_NAMES for part in rel_parts):
            continue
        if path.is_relative_to(root):
            rel = path.relative_to(root).as_posix()
            if _is_generated_or_excluded(rel):
                continue
            if path.suffix.lower() not in SCAN_SUFFIXES:
                continue
        elif path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        yield path


def _resolve_inputs(root: Path, paths: Sequence[str | Path]) -> list[Path]:
    inputs: list[Path] = []
    if paths:
        for raw in paths:
            candidate = Path(raw)
            if not candidate.is_absolute():
                rooted = root / candidate
                candidate = rooted if rooted.exists() else candidate
            inputs.append(candidate)
    else:
        inputs.append(root)
    files: list[Path] = []
    for item in inputs:
        files.extend(_walk_files(item, root))
    return sorted({path.resolve() for path in files})


def _append_issue(
    issues: list[HygieneIssue],
    *,
    code: str,
    rel: str,
    line: int,
    message: str,
    match: str = "",
) -> None:
    issues.append(
        HygieneIssue(code=code, path=rel, line=line, message=message, match=match)
    )


def _scan_line_markers(
    line: str,
    *,
    rel: str,
    number: int,
    issues: list[HygieneIssue],
) -> None:
    for match in _TODO_RE.finditer(line):
        _append_issue(
            issues,
            code="todo-marker",
            rel=rel,
            line=number,
            message=(
                _join("TO", "DO")
                + "/"
                + _join("FIX", "ME")
                + "/"
                + _join("X", "XX")
                + " marker"
            ),
            match=match.group(0),
        )


def _comment_and_docstring_checks(
    text: str,
    *,
    rel: str,
    config: HygieneConfig,
    issues: list[HygieneIssue],
) -> None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None

    def check_prose(prose: str, start_line: int) -> None:
        for match in _HISTORICAL_RE.finditer(prose):
            _append_issue(
                issues,
                code="historical-narrative",
                rel=rel,
                line=start_line,
                message="historical narrative wording in comment or docstring",
                match=match.group(0),
            )

    if tree is not None:
        for node in ast.walk(tree):
            if not isinstance(
                node,
                (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                continue
            body = getattr(node, "body", None)
            if not body:
                continue
            first = body[0]
            if not (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                continue
            start = getattr(first, "lineno", 1)
            end = getattr(first, "end_lineno", start)
            span = end - start + 1
            if config.max_docstring_lines > 0 and span > config.max_docstring_lines:
                _append_issue(
                    issues,
                    code="long-docstring",
                    rel=rel,
                    line=start,
                    message=(
                        f"docstring spans {span} lines "
                        f"(max {config.max_docstring_lines})"
                    ),
                )
            check_prose(str(first.value.value), start)

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        tokens = []
    full_line_comments: list[tuple[int, str]] = []
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        line_text = token.line
        prefix = line_text[: token.start[1]]
        comment = token.string
        comment_body = comment[1:] if comment.startswith("#") else comment
        check_prose(comment_body, token.start[0])
        if prefix.strip() == "":
            full_line_comments.append((token.start[0], comment))

    block_start: int | None = None
    block_last: int | None = None
    block_length = 0
    for number, _comment in full_line_comments:
        if block_start is None:
            block_start = block_last = number
            block_length = 1
        elif number == (block_last or 0) + 1:
            block_last = number
            block_length += 1
        else:
            if config.max_comment_lines > 0 and block_length > config.max_comment_lines:
                _append_issue(
                    issues,
                    code="long-comment",
                    rel=rel,
                    line=block_start,
                    message=(
                        f"comment block spans {block_length} lines "
                        f"(max {config.max_comment_lines})"
                    ),
                )
            block_start = block_last = number
            block_length = 1
    if (
        block_start is not None
        and config.max_comment_lines > 0
        and block_length > config.max_comment_lines
    ):
        _append_issue(
            issues,
            code="long-comment",
            rel=rel,
            line=block_start,
            message=(
                f"comment block spans {block_length} lines "
                f"(max {config.max_comment_lines})"
            ),
        )


def scan_file(
    path: Path,
    root: Path,
    *,
    config: HygieneConfig | None = None,
) -> list[HygieneIssue]:
    """Return hygiene issues for one file."""
    if _looks_binary(path):
        return []
    actual_config = config or HygieneConfig()
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    rel = _relative(root, path)
    issues: list[HygieneIssue] = []
    is_desktop_file = path.suffix.lower() == ".desktop"
    for number, line in enumerate(text.splitlines(), 1):
        _scan_line_markers(line, rel=rel, number=number, issues=issues)
        if (
            actual_config.max_line_length > 0
            and len(line) > actual_config.max_line_length
            and not (len(line) > 500 and "data:" in line)
            and not (is_desktop_file and line.startswith("MimeType="))
        ):
            _append_issue(
                issues,
                code="long-line",
                rel=rel,
                line=number,
                message=(
                    f"line is {len(line)} characters "
                    f"(max {actual_config.max_line_length})"
                ),
            )
    if path.suffix.lower() == ".py":
        _comment_and_docstring_checks(text, rel=rel, config=actual_config, issues=issues)
    return issues


def _load_baseline(path: Path) -> tuple[tuple[str, int | None], ...]:
    if not path.is_file():
        return ()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    entries = payload.get("issues", payload) if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        return ()
    result: list[tuple[str, int | None]] = []
    for entry in entries:
        if isinstance(entry, str):
            result.append((entry, None))
        elif isinstance(entry, dict):
            path_value = str(entry.get("path", ""))
            code = str(entry.get("code", ""))
            if not path_value or not code:
                continue
            line_value = entry.get("line")
            line = int(line_value) if isinstance(line_value, int) else None
            result.append((f"{path_value}:{code}", line))
    return tuple(result)


def _matches_baseline(issue: HygieneIssue, baseline: Sequence[tuple[str, int | None]]) -> bool:
    for fingerprint, line in baseline:
        if fingerprint != issue.fingerprint:
            continue
        if line is None or line == issue.line:
            return True
    return False


def write_baseline(path: Path, issues: Sequence[HygieneIssue]) -> None:
    """Write a deterministic baseline JSON document for the current issues."""
    entries = sorted({(issue.path, issue.line, issue.code) for issue in issues})
    payload = {
        "issues": [
            {
                "path": path_value,
                "code": code,
                "line": line,
            }
            for path_value, line, code in entries
        ]
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def check_hygiene(
    root: Path = REPO_ROOT,
    paths: Sequence[str | Path] | None = None,
    *,
    config: HygieneConfig | None = None,
    baseline_path: Path | None = None,
) -> HygieneReport:
    """Scan ``root`` (or explicit ``paths``) and apply the hygiene rules."""
    root = root.resolve()
    actual_config = config or HygieneConfig()
    files = _resolve_inputs(root, tuple(paths or ()))
    issues: list[HygieneIssue] = []
    scanned = 0
    for path in files:
        if not path.is_file():
            continue
        rel = _relative(root, path)
        if path.is_relative_to(root) and _is_generated_or_excluded(rel):
            continue
        if _looks_binary(path):
            continue
        scanned += 1
        issues.extend(scan_file(path, root, config=actual_config))
    baseline = _load_baseline(baseline_path) if baseline_path is not None else ()
    remaining: list[HygieneIssue] = []
    baselined = 0
    for issue in issues:
        if _matches_baseline(issue, baseline):
            baselined += 1
        else:
            remaining.append(issue)
    ordered = tuple(
        sorted(
            remaining,
            key=lambda item: (item.path, item.line, item.code, item.match),
        )
    )
    return HygieneReport(
        root=root,
        files_scanned=scanned,
        issues=ordered,
        baselined_count=baselined,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="optional files or directories to scan")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    parser.add_argument(
        "--path",
        action="append",
        default=[],
        help="additional explicit file or directory (repeatable)",
    )
    parser.add_argument(
        "--max-line-length",
        type=int,
        default=DEFAULT_MAX_LINE_LENGTH,
        help=f"maximum line length (default {DEFAULT_MAX_LINE_LENGTH}; 0 disables)",
    )
    parser.add_argument(
        "--max-comment-lines",
        type=int,
        default=DEFAULT_MAX_COMMENT_LINES,
        help=f"maximum consecutive comment lines (default {DEFAULT_MAX_COMMENT_LINES})",
    )
    parser.add_argument(
        "--max-docstring-lines",
        type=int,
        default=DEFAULT_MAX_DOCSTRING_LINES,
        help=f"maximum docstring span in lines (default {DEFAULT_MAX_DOCSTRING_LINES})",
    )
    parser.add_argument("--baseline", type=Path, default=None, help="baseline JSON path")
    parser.add_argument(
        "--write-baseline",
        type=Path,
        default=None,
        help="write current findings to this baseline JSON path",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    explicit = [*args.paths, *args.path]
    config = HygieneConfig(
        max_line_length=max(0, args.max_line_length),
        max_comment_lines=max(0, args.max_comment_lines),
        max_docstring_lines=max(0, args.max_docstring_lines),
    )
    report = check_hygiene(root, explicit, config=config)
    if args.write_baseline is not None:
        write_baseline(args.write_baseline, report.issues)
    if args.baseline is not None:
        report = check_hygiene(root, explicit, config=config, baseline_path=args.baseline)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        for issue in report.issues:
            print(issue.format())
        if report.baselined_count:
            print(f"Baseline suppressed {report.baselined_count} issue(s).")
        if report.ok:
            print(
                f"Hygiene check passed ({report.files_scanned} files scanned, "
                f"{report.baselined_count} baselined)."
            )
        else:
            print(
                f"Hygiene check failed: {len(report.issues)} issue(s) "
                f"in {report.files_scanned} files scanned.",
                file=sys.stderr,
            )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
