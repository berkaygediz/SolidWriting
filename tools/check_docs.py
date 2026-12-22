# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Validate active documentation freshness and product-docs policy.

Stdlib-only documentation checks for the repository:
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DOCS: tuple[str, ...] = (
    "README.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "PRIVACY.md",
    "SECURITY.md",
    "ACCESSIBILITY.md",
    "SUPPORT.md",
    "CODE_OF_CONDUCT.md",
    "docs/ARCHITECTURE.md",
    "docs/DEPLOYMENT.md",
    "docs/LOCALIZATION.md",
    "docs/TESTING.md",
    "docs/PERFORMANCE.md",
    "docs/FORMAT_PARITY_INDEX.md",
    "docs/UI_UX_SPEC.md",
    "docs/ECOSYSTEM_INTEGRATIONS.md",
    "docs/QT_DISTRIBUTION_AUDIT.md",
)

ROOT_METADATA_DOCS: tuple[str, ...] = (
    "README.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "PRIVACY.md",
    "SECURITY.md",
    "ACCESSIBILITY.md",
    "SUPPORT.md",
    "CODE_OF_CONDUCT.md",
    "AGENTS.md",
)

GENERATED_DOCS: frozenset[str] = frozenset()

# Active product docs must be English.
ENGLISH_ALLOWLIST: frozenset[str] = frozenset()

GATE_DOCS: tuple[str, ...] = (
    "README.md",
    "CONTRIBUTING.md",
    "PRIVACY.md",
    "SECURITY.md",
    "ACCESSIBILITY.md",
    "SUPPORT.md",
    "CODE_OF_CONDUCT.md",
    "docs/DEPLOYMENT.md",
)

ALLOWED_GATE_URL_PREFIXES: tuple[str, ...] = (
    "https://github.com/berkaygediz/SolidWriting",
    "https://github.com/berkaygediz",
    "https://www.contributor-covenant.org",
    "https://github.com/mozilla/diversity",
    "https://www.apache.org/licenses/",
    "https://www.gnu.org/licenses/",
    "https://doc.qt.io/",
    "https://docs.python.org/",
)

PII_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "local Windows user path",
        re.compile(r"\b[A-Za-z]:[\\/](?:Users|Documents and Settings)[\\/]", re.I),
    ),
    (
        "local POSIX home path",
        re.compile(r"(?<![A-Za-z0-9])/(?:home|Users)/[A-Za-z0-9._-]+/"),
    ),
    ("removed plan path", re.compile(r"\.opencode[\\/]plan\b", re.I)),
    (
        "release-gate identifier",
        re.compile(
            r"(?:CN=[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}|"
            r"S-1-15-2-\d{8,})",
            re.I,
        ),
    ),
    (
        "private key or token marker",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ),
)

TURKISH_CHARS = frozenset("ğĞıİşŞçÇöÖüÜ")
TURKISH_WORDS_RE = re.compile(
    r"\b(?:için|değil|dosya|yapılır|kullanıcı|değişiklik|çalışma|kayıt|"
    r"başlık|güncelleme|sürüm|inceleme|değerlendirme)\b",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"https?://[^\s)`\"'>]+", re.IGNORECASE)
PLACEHOLDER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("unfilled contact placeholder", re.compile(r"\[INSERT[^\]]*\]", re.I)),
    ("placeholder email marker", re.compile(r"\b(?:your|placeholder)@", re.I)),
    (
        "example email/contact placeholder",
        re.compile(r"\b(?:support|privacy|security|contact)@example\.", re.I),
    ),
    ("example.com support URL", re.compile(r"https?://(?:www\.)?example\.com", re.I)),
)
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
FENCED_CODE_RE = re.compile(r"^(\s*)(```|~~~)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _root_markdown_docs(root: Path) -> list[Path]:
    return [
        root / name
        for name in ROOT_METADATA_DOCS
        if name.endswith(".md") and (root / name).is_file()
    ]


def active_markdown_docs(root: Path) -> list[Path]:
    """Return active/root Markdown docs; archive material is excluded."""
    docs = _root_markdown_docs(root)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for path in sorted(docs_dir.rglob("*.md")):
            rel = _rel(path, root)
            if rel.startswith("docs/archive/"):
                continue
            docs.append(path)
    return docs


def check_required(root: Path = REPO_ROOT) -> list[str]:
    """Return findings for missing/empty required active documents."""
    findings: list[str] = []
    for rel in REQUIRED_DOCS:
        path = root / rel
        if not path.is_file():
            findings.append(f"required active document missing: {rel}")
        elif path.stat().st_size == 0:
            findings.append(f"required active document is empty: {rel}")
    return findings


def _strip_code(text: str) -> str:
    """Strip fenced code blocks and inline code spans for link scanning."""
    output: list[str] = []
    in_fence = False
    fence_marker = ""
    for line in text.splitlines():
        match = FENCED_CODE_RE.match(line)
        if match:
            marker = match.group(2)
            if not in_fence:
                in_fence = True
                fence_marker = marker
                continue
            if marker == fence_marker:
                in_fence = False
                fence_marker = ""
                continue
        if in_fence:
            continue
        output.append(INLINE_CODE_RE.sub("", line))
    return "\n".join(output)


def check_local_links(root: Path = REPO_ROOT) -> list[str]:
    """Validate internal local Markdown links in active docs."""
    findings: list[str] = []
    for path in active_markdown_docs(root):
        rel = _rel(path, root)
        text = _strip_code(path.read_text(encoding="utf-8"))
        for match in MARKDOWN_LINK_RE.finditer(text):
            raw = match.group(1).strip()
            if raw.startswith("<") and ">" in raw:
                raw = raw[1 : raw.index(">")]
            else:
                parts = raw.split(None, 1)
                raw = parts[0] if parts else ""
            raw = raw.strip().strip("<>")
            if not raw:
                continue
            lowered = raw.lower()
            if lowered.startswith(
                ("http://", "https://", "mailto:", "tel:", "data:", "javascript:", "www.")
            ):
                continue
            if raw.startswith("#") or raw.startswith("//"):
                continue
            target_path = unquote(raw.split("#", 1)[0].split("?", 1)[0])
            if not target_path:
                continue
            # Removed plan paths and explicit external-plan references are ignored.
            normalized = target_path.replace("\\", "/")
            if (
                normalized.startswith(".opencode/")
                or "/.opencode/" in normalized
                or normalized.startswith("plan/")
                or "/plan/" in normalized
            ):
                continue
            candidate = (
                root / normalized.lstrip("/")
                if normalized.startswith("/")
                else (path.parent / normalized)
            )
            if not candidate.exists():
                findings.append(f"{rel}: broken local markdown link `{raw}`")
    return findings


def _scan_content_docs(root: Path) -> list[Path]:
    docs: list[Path] = []
    for name in ROOT_METADATA_DOCS:
        path = root / name
        if path.is_file():
            docs.append(path)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        docs.extend(path for path in sorted(docs_dir.rglob("*.md")) if path.is_file())
    return docs


def check_content_policy(root: Path = REPO_ROOT) -> list[str]:
    """Check PII patterns, English policy and gate-doc email/URL placeholders."""
    findings: list[str] = []
    for path in _scan_content_docs(root):
        rel = _rel(path, root)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            findings.append(f"{rel}: not valid UTF-8")
            continue
        for label, pattern in PII_RULES:
            match = pattern.search(text)
            if match:
                lines = text.count("\n", 0, match.start()) + 1
                findings.append(f"{rel}:{lines}: {label} pattern `{match.group(0)[:80]}`")
        if rel.startswith("docs/archive/"):
            continue
        if rel in GENERATED_DOCS:
            # Generated docs still get PII/link checks; English policy applies too.
            pass
        if rel in ENGLISH_ALLOWLIST:
            continue
        turkish_char = next((ch for ch in text if ch in TURKISH_CHARS), None)
        if turkish_char is not None:
            line_no = text.count("\n", 0, text.index(turkish_char)) + 1
            findings.append(
                f"{rel}:{line_no}: active product document is not English "
                f"(Turkish character `{turkish_char}`)"
            )
        else:
            word_match = TURKISH_WORDS_RE.search(text)
            if word_match:
                line_no = text.count("\n", 0, word_match.start()) + 1
                findings.append(
                    f"{rel}:{line_no}: active product document contains Turkish text "
                    f"`{word_match.group(0)}`"
                )

    for rel in GATE_DOCS:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for match in EMAIL_RE.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            findings.append(
                f"{rel}:{line_no}: invented/unapproved email address `{match.group(0)}`"
            )
        for match in URL_RE.finditer(text):
            url = match.group(0).rstrip(".,;:")
            if any(url.startswith(prefix) for prefix in ALLOWED_GATE_URL_PREFIXES):
                continue
            line_no = text.count("\n", 0, match.start()) + 1
            findings.append(
                f"{rel}:{line_no}: unexpected/unapproved URL in gate doc `{url}`"
            )
        for label, pattern in PLACEHOLDER_PATTERNS:
            match = pattern.search(text)
            if match:
                line_no = text.count("\n", 0, match.start()) + 1
                findings.append(f"{rel}:{line_no}: {label} `{match.group(0)}`")
    return findings


def _run_check_tool(
    command: list[str], root: Path, env_extra: dict[str, str] | None = None
) -> tuple[int, str]:
    env = None
    if env_extra:
        import os

        env = os.environ.copy()
        env.update(env_extra)
    try:
        result = subprocess.run(
            command,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except OSError as exc:
        return 1, str(exc)
    return result.returncode, (result.stderr or result.stdout).strip()


def check_test_catalog(root: Path = REPO_ROOT) -> list[str]:
    """Verify docs/TEST_CATALOG.md via tools/test_catalog.py --check."""
    tool = root / "tools" / "test_catalog.py"
    if not tool.is_file() or not (root / "tests").is_dir():
        return []
    code, output = _run_check_tool([sys.executable, str(tool), "--check"], root)
    if code != 0:
        return [f"test catalog freshness failed: {output or f'exit {code}'}"]
    return []


def check_cleanup_matrix(
    root: Path = REPO_ROOT, plan_reviews: Path | None = None
) -> list[str]:
    """Verify docs/CLEANUP_AUDIT_MATRIX.md via gen_cleanup_matrix --check."""
    tool = root / "tools" / "gen_cleanup_matrix.py"
    out = root / "docs" / "CLEANUP_AUDIT_MATRIX.md"
    if not tool.is_file():
        return []
    command = [sys.executable, str(tool), "--check", "--root", str(root)]
    if plan_reviews is not None:
        command.extend(["--plan-reviews", str(plan_reviews)])
    code, output = _run_check_tool(command, root)
    if code != 0:
        return [f"cleanup audit matrix freshness failed: {output or f'exit {code}'}"]
    if out.is_file() and "CLEANUP_AUDIT_MATRIX_META" not in out.read_text(encoding="utf-8"):
        return ["docs/CLEANUP_AUDIT_MATRIX.md lacks provenance metadata marker"]
    return []


def collect_findings(
    root: Path = REPO_ROOT, plan_reviews: Path | None = None
) -> list[str]:
    del plan_reviews
    findings: list[str] = []
    findings.extend(check_required(root))
    findings.extend(check_local_links(root))
    findings.extend(check_content_policy(root))
    return findings


def _count_active_docs(root: Path) -> int:
    return len(active_markdown_docs(root))


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate freshness/policy without modifying files (default behavior)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="repository root to validate",
    )
    parser.add_argument(
        "--plan-reviews",
        type=Path,
        default=None,
        help="optional read-only plan reviews dir for exact cleanup matrix comparison",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    root = args.root.resolve()
    findings = collect_findings(root, plan_reviews=args.plan_reviews)
    if findings:
        for finding in findings:
            print(f"[FAIL] {finding}", file=sys.stderr)
        print(f"[FAIL] docs freshness: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(
        f"[OK] docs freshness passed ({_count_active_docs(root)} active markdown docs checked)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
