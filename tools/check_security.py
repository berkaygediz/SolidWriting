# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Deterministic security gate for active production source and release metadata.

The scanner is stdlib-only and evidence-based. It checks:
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_SCAN_ROOTS: tuple[str, ...] = (
    "solidwriting",
    "tools",
    "packaging",
    ".github/workflows",
    "solidwriting-web",
)

SCAN_SUFFIXES = frozenset(
    {
        "",
        ".c",
        ".cpp",
        ".css",
        ".desktop",
        ".gradle",
        ".h",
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
        ".sh",
        ".spec",
        ".toml",
        ".ts",
        ".xml",
        ".yaml",
        ".yml",
    }
)

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".opencode",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
    }
)

SKIP_PATH_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("docs", "archive"),
    ("tools", "fixtures"),
    ("packaging", "android", "licenses"),
    ("packaging", "web", "site"),
    ("packaging", "web", ".cache"),
    ("solidwriting", "assets", "fonts"),
    ("solidwriting-web", "dist"),
    ("solidwriting-web", "vendor"),
)

GENERATED_SKIP_PATHS = frozenset(
    {
        "unified_libs/hyphenation/hyph_data.py",
        "unified_libs/math/layout/stix_ink_data.py",
        "unified_libs/textprep/_unicode/_segdata.py",
        "unified_libs/unicode_text/_segdata.py",
    }
)

# These files intentionally define regexes/redaction rules containing the
# forbidden marker strings; they are checker utilities, not shipping code.
PATTERN_DEFINITION_FILES = frozenset(
    {
        "tools/check_security.py",
        "tools/check_docs.py",
            "tools/check_hygiene.py",
        "tools/check_licenses.py",
    }
)


@dataclass(frozen=True, slots=True)
class SecurityFinding:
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


@dataclass(frozen=True, slots=True)
class AllowEntry:
    code: str
    path: str
    line: int
    reason: str


# Exact file:line allowlist for existing narrow cases. A new location or a
# different rule at the same location is never suppressed. A29 removed the
# former page-cache pickle loaders, so no pickle-deserialization entry belongs
# here: any production pickle.load(s) call must fail the gate.
ALLOWLIST: tuple[AllowEntry, ...] = ()

# The Android builder file legitimately contains a debug-only test-copy branch
# beside its guarded release path. This narrow exemption applies only to that
# exact file, only to the known debug-only line snippets, and only while the
# release guards (debuggable false, bundleRelease, resolve_release_signing,
# app-debug.apk) remain present in the same file.
ANDROID_BUILDER_PATH = "packaging/android/windows_native/build_windows_native_apk.py"
NARROW_EXEMPTIONS: tuple[dict[str, Any], ...] = (
    {
        "path": ANDROID_BUILDER_PATH,
        "codes": ["debuggable-true", "debug-signing", "debug-keystore"],
        "reason": (
            "debug-only local test-copy APK branch in the Android native builder; "
            "the same file carries the release guards (bundleRelease, debuggable false, "
            "resolve_release_signing rejecting missing owner upload-keystore credentials "
            "and producing app-release.aab); any other debug signing use still fails"
        ),
    },
)

# Required named security regressions. Missing files/names fail the gate.
REQUIRED_REGRESSION_TESTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "progressive layout",
        "tests/test_progressive_layout_state_and_readouts.py",
        (
            "test_progressive_partials_are_monotonic_bounded_and_match_sync_pdf_measure",
            "test_footer_in_install_gap_stays_provisional_until_final_state",
        ),
    ),
    (
        "security defaults",
        "tests/test_security_defaults_and_integration_hardening.py",
        (
            "test_meshranium_policy_defaults_deny_all_apps",
            "test_meshranium_source_identity_not_client_asserted",
            "test_meshranium_relay_defaults_off_and_requires_consent_session",
            "test_live_mcp_defaults_off_on_fresh_profile",
            "test_live_mcp_rejects_unauthenticated_actions",
        ),
    ),
    (
        "recovery storage security",
        "tests/test_recovery_storage_security.py",
        (
            "test_recovery_a36_dpapi_backend_encrypts_and_roundtrips",
            "test_recovery_a36_linux_secret_service_fallback_key_file_is_0600_with_warning",
            "test_recovery_a36_tampered_and_truncated_drafts_are_skipped_and_rejected",
            "test_recovery_a36_retention_prunes_expired_and_caps_twenty_drafts",
        ),
    ),
    (
        "android SAF validation",
        "tests/test_android_saf_save_export_validation.py",
        (
            "test_android_saf_local_write_rejects_empty_and_partial_outputs",
            "test_android_saf_save_as_docx_content_uri_preserves_uri_and_retargets_save",
            "test_android_activity_takes_persistable_uri_permission",
        ),
    ),
    (
        "license",
        "tests/test_check_tools.py",
        (
            "test_check_licenses_valid_fixture_passes_and_reports_counts",
        ),
    ),
    (
        "license notices",
        "tests/test_legal_notices.py",
        (
            "test_official_copyright_line_in_notice_pyproject_and_about_dialog",
            "test_third_party_notices_include_bootstrap_icons_and_ofl_font_records",
        ),
    ),
    (
        "pdf backend",
        "tests/test_pdf_backend.py",
        (
            "test_sw_pdf_backend_fpdf2_environment_variable_is_ignored",
            "test_fpdf_document_module_is_removed",
        ),
    ),
    (
        "runtime safety",
        "tests/test_runtime_safety.py",
        (
            "test_runtime_dispatch_rolls_back_partial_ops_and_seam_failures",
            "test_undo_manager_caps_history_to_step_budget_keeping_newest",
            "test_crash_hooks_use_opt_in_diagnostics_and_delegate",
            "test_default_startup_opens_no_network_sockets",
        ),
    ),
    (
        "security gate",
        "tests/test_security_gate.py",
        (
            "test_security_gate_clean_repository_passes",
            "test_security_gate_required_regression_tests_exist",
            "test_security_gate_url_schema_allowlist_corpus",
            "test_security_gate_open_external_url_rejects_unsafe_schemes",
            "test_security_gate_forbids_pillow_imagemath_usage",
        ),
    ),
)

# Shipping metadata/legal-link files: HTTP links are forbidden there.
SHIPPING_METADATA_SUFFIXES = frozenset(
    {".iss", ".spec", ".xml", ".plist", ".desktop", ".yml", ".yaml", ".html"}
)
_HTTP_EXEMPT_LINE_RE = re.compile(
    r"xmlns|<!DOCTYPE|schemas\.|purl\.org|w3\.org|apple\.com/DTDs|"
    r"freedesktop\.org|mime-info|scripts\.sil\.org|apache\.org|adobe\.com",
    re.IGNORECASE,
)

_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
)
_TOKEN_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "hardcoded-token",
        "AWS access key identifier",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "hardcoded-token",
        "GitHub token literal",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "hardcoded-token",
        "Slack token literal",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    (
        "hardcoded-token",
        "Google API key literal",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    (
        "hardcoded-token",
        "provider secret key literal",
        re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    ),
    (
        "hardcoded-token",
        "JWT-like token literal",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
    ),
)
_SENSITIVE_ASSIGN_RE = re.compile(
    r"(?i)\b(?:password|passwd|api[_-]?key|apikey|secret|auth[_-]?token|"
    r"access[_-]?token|private[_-]?key|client[_-]?secret)\b"
    r"\s*(?::[^=\n]+)?=\s*(['\"])([^'\"\n]{8,})\1"
)
_ASSIGN_PLACEHOLDER_VALUES = frozenset(
    {
        "changeme",
        "placeholder",
        "example",
        "example123",
        "password",
        "secret",
        "testsecret",
    }
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_EMAIL_PLACEHOLDER_DOMAINS = ("example.com", "example.org", "example.net", ".invalid", ".test")
_LOCAL_USER_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[/\\]Users[/\\][A-Za-z0-9_.-]+|"
    r"(?<![A-Za-z0-9_])/(?:Users|mnt/[a-z]/Users)/[A-Za-z0-9_.-]+)"
)
_LOCAL_USER_PATH_PLACEHOLDERS = frozenset(
    {"user", "username", "you", "yourname", "runner", "admin", "example", "alice", "bob", "public"}
)
_PDF_REMNANT_RE = re.compile(
    r"\bSW_PDF_BACKEND\b|\bfpdf2?\b|\bfpdf_document\b"
)
_SOURCE_APP_TRUST_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "source-app-trust",
        re.compile(r"\ballow_unknown_apps\s*[:=]\s*True\b"),
    ),
    (
        "source-app-trust",
        re.compile(
            r"\b(?:src|source|trusted|authorized|policy|allowed)_?app(?:_key)?\s*=\s*"
            r"extract_source_app\s*\("
        ),
    ),
    (
        "source-app-trust",
        re.compile(r"\b\w+\s*=\s*extract_source_app\s*\("),
    ),
    (
        "source-app-trust",
        re.compile(
            r"\b(?:src|source)_app\s*=\s*canonical_app_key\s*\(\s*"
            r"(?:str\s*\(\s*)?(?:envelope|payload)"
        ),
    ),
    (
        "source-app-trust",
        re.compile(
            r"\bsource_app\s*=\s*(?:str\()?\s*(?:envelope|payload)"
            r"(?:\.source|\.payload|\.get\()"
        ),
    ),
    (
        "source-app-trust",
        re.compile(
            r"dispatch_envelope\([^)]*source_app\s*=\s*extract_source_app",
            re.DOTALL,
        ),
    ),
    (
        "source-app-trust",
        re.compile(
            r"(?:is_allowed|has_consent|grant_consent|is_path_allowed)\("
            r"[^)]*source_app\s*=\s*extract_source_app",
            re.DOTALL,
        ),
    ),
)
_DEBUG_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "debuggable-true",
        "debuggable=true in a release template/manifest/branch",
        re.compile(r"(?i)\bdebuggable\s*(?:=|:)?\s*[\"']?true\b"),
    ),
    (
        "allow-backup-true",
        "Android allowBackup=true in a release manifest",
        re.compile(r'(?i)allowBackup\s*=\s*"true"'),
    ),
    (
        "debug-keystore",
        "debug keystore/signing literal in packaging",
        re.compile(
            r"(?i)debug\.keystore|androiddebugkey|CN=Android Debug|pass:android"
        ),
    ),
    (
        "debug-signing",
        "debug signing/build variant literal in release packaging",
        re.compile(
            r"(?i)\b(?:assembleDebug|signingConfigs\.debug)\b|"
            r"signingConfig\s+signingConfigs\.debug"
        ),
    ),
    (
        "debug-password",
        "hardcoded Android debug password assignment",
        re.compile(r"(?i)(?:store|key)Password\s*[:=]\s*[\"']android[\"']"),
    ),
    (
        "weak-crypto-regex",
        "MD5/SHA-1 constructor usage",
        re.compile(r"(?i)\bhashlib\.(?:md5|sha1)\s*\("),
    ),
)

_SUBPROCESS_CALLS = frozenset({"run", "Popen", "call", "check_call", "check_output"})
_OS_SHELL_CALLS = frozenset({"system", "popen"})


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_excluded_path(rel: str) -> bool:
    if rel in GENERATED_SKIP_PATHS:
        return True
    parts = rel.split("/")
    if any(part in SKIP_DIR_NAMES for part in parts):
        return True
    for prefix in SKIP_PATH_PREFIXES:
        if tuple(parts[: len(prefix)]) == prefix:
            return True
    return False


def _iter_files(root: Path, paths: Sequence[str] | None = None) -> list[Path]:
    discovered: list[Path] = []
    if paths:
        targets = []
        for raw in paths:
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = root / candidate
            targets.append(candidate)
    else:
        targets = [root / rel for rel in DEFAULT_SCAN_ROOTS]
    seen: set[Path] = set()
    for target in targets:
        if target.is_file():
            files = [target]
        elif target.is_dir():
            files = sorted(path for path in target.rglob("*") if path.is_file())
        else:
            continue
        for path in files:
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            rel = _rel(resolved, root.resolve())
            if rel.startswith("docs/"):
                continue
            if _is_excluded_path(rel):
                continue
            suffix = path.suffix.lower()
            if suffix not in SCAN_SUFFIXES:
                continue
            discovered.append(resolved)
    return sorted(discovered, key=lambda item: _rel(item, root.resolve()))


def _line_for_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _is_allowlisted(code: str, path: str, line: int) -> bool:
    return any(
        entry.code == code and entry.path == path and entry.line == line
        for entry in ALLOWLIST
    )


def _add_finding(
    findings: list[SecurityFinding],
    *,
    code: str,
    path: str,
    line: int,
    message: str,
    match: str = "",
) -> None:
    if _is_allowlisted(code, path, line):
        return
    findings.append(
        SecurityFinding(
            code=code,
            path=path,
            line=line,
            message=message,
            match=match[:120],
        )
    )


def _scan_text_rules(rel: str, text: str, findings: list[SecurityFinding]) -> None:
    for match in _PRIVATE_KEY_RE.finditer(text):
        _add_finding(
            findings,
            code="hardcoded-secret",
            path=rel,
            line=_line_for_offset(text, match.start()),
            message="private key material literal",
            match=match.group(0),
        )
    for code, message, pattern in _TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            _add_finding(
                findings,
                code=code,
                path=rel,
                line=_line_for_offset(text, match.start()),
                message=message,
                match=match.group(0),
            )
    for match in _SENSITIVE_ASSIGN_RE.finditer(text):
        value = match.group(2)
        lower = value.lower()
        if (
            lower in _ASSIGN_PLACEHOLDER_VALUES
            or value.startswith(("$", "{", "<", "%", "env.", "os.environ"))
            or "*" * 3 in value
        ):
            continue
        _add_finding(
            findings,
            code="hardcoded-secret",
            path=rel,
            line=_line_for_offset(text, match.start()),
            message="sensitive name assigned a string literal",
            match=match.group(0).split("=", 1)[0],
        )
    for match in _EMAIL_RE.finditer(text):
        email = match.group(0)
        lowered = email.lower()
        if any(lowered.endswith(domain) for domain in _EMAIL_PLACEHOLDER_DOMAINS):
            continue
        _add_finding(
            findings,
            code="personal-email",
            path=rel,
            line=_line_for_offset(text, match.start()),
            message="hardcoded email/account address",
            match=email,
        )
    for match in _LOCAL_USER_PATH_RE.finditer(text):
        hit = match.group(0)
        leaf = re.split(r"[/\\]", hit)[-1].lower()
        if leaf in _LOCAL_USER_PATH_PLACEHOLDERS:
            continue
        _add_finding(
            findings,
            code="local-user-path",
            path=rel,
            line=_line_for_offset(text, match.start()),
            message="hardcoded local user directory path",
            match=hit,
        )
    for code, pattern in _SOURCE_APP_TRUST_RES:
        for match in pattern.finditer(text):
            _add_finding(
                findings,
                code=code,
                path=rel,
                line=_line_for_offset(text, match.start()),
                message="client-asserted source_app trust or unsafe policy default",
                match=match.group(0),
            )
    for match in _PDF_REMNANT_RE.finditer(text):
        _add_finding(
            findings,
            code="pdf-backend-remnant",
            path=rel,
            line=_line_for_offset(text, match.start()),
            message="removed fpdf2/SW_PDF_BACKEND production remnant",
            match=match.group(0),
        )
    for code, message, pattern in _DEBUG_PATTERNS:
        for match in pattern.finditer(text):
            _add_finding(
                findings,
                code=code,
                path=rel,
                line=_line_for_offset(text, match.start()),
                message=message,
                match=match.group(0),
            )
    suffix = Path(rel).suffix.lower()
    if suffix in SHIPPING_METADATA_SUFFIXES or rel.startswith(".github/workflows/"):
        for match in re.finditer(r"https?://[^\s\"'<>`]+", text, re.IGNORECASE):
            url = match.group(0)
            if url.lower().startswith("https://"):
                continue
            line_no = _line_for_offset(text, match.start())
            line = text.splitlines()[line_no - 1] if text.splitlines() else ""
            if _HTTP_EXEMPT_LINE_RE.search(line):
                continue
            _add_finding(
                findings,
                code="http-shipping-link",
                path=rel,
                line=line_no,
                message="non-HTTPS URL in shipping manifest/legal-link metadata",
                match=url,
            )


def _attr_root_name(node: ast.AST) -> str | None:
    current = node
    while isinstance(current, ast.Attribute):
        current = current.value
    if isinstance(current, ast.Name):
        return current.id
    return None


class _PythonSecurityVisitor(ast.NodeVisitor):
    def __init__(self, rel: str, findings: list[SecurityFinding]) -> None:
        self.rel = rel
        self.findings = findings
        self.pickle_modules: set[str] = set()
        self.pickle_functions: set[str] = set()
        self.yaml_modules: set[str] = set()
        self.yaml_functions: set[str] = set()
        self.hashlib_modules: set[str] = set()
        self.weak_hash_functions: set[str] = set()
        self.subprocess_modules: set[str] = set()
        self.subprocess_functions: set[str] = set()
        self.os_modules: set[str] = set()
        self.os_shell_functions: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            local = alias.asname or alias.name
            if alias.name == "pickle":
                self.pickle_modules.add(local)
            elif alias.name == "yaml":
                self.yaml_modules.add(local)
            elif alias.name == "hashlib":
                self.hashlib_modules.add(local)
            elif alias.name == "subprocess":
                self.subprocess_modules.add(local)
            elif alias.name == "os":
                self.os_modules.add(local)
            elif alias.name == "PIL.ImageMath" or alias.name.startswith("PIL.ImageMath."):
                self._add(
                    node,
                    "pillow-imagemath",
                    "PIL.ImageMath is forbidden (CWE-190 integer divide/modulo SIGFPE risk)",
                    alias.name,
                )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            local = alias.asname or alias.name
            if module == "PIL.ImageMath" or (module == "PIL" and alias.name == "ImageMath"):
                self._add(
                    node,
                    "pillow-imagemath",
                    "PIL.ImageMath is forbidden (CWE-190 integer divide/modulo SIGFPE risk)",
                    f"{module}.{alias.name}",
                )
            elif module == "pickle" and alias.name in {"load", "loads"}:
                self.pickle_functions.add(local)
            elif module == "yaml" and alias.name == "load":
                self.yaml_functions.add(local)
            elif module == "hashlib" and alias.name in {"md5", "sha1"}:
                self.weak_hash_functions.add(local)
            elif module == "subprocess" and alias.name in _SUBPROCESS_CALLS:
                self.subprocess_functions.add(local)
            elif module == "os" and alias.name in _OS_SHELL_CALLS:
                self.os_shell_functions.add(local)
        self.generic_visit(node)

    def _add(self, node: ast.AST, code: str, message: str, match: str = "") -> None:
        _add_finding(
            self.findings,
            code=code,
            path=self.rel,
            line=getattr(node, "lineno", 1),
            message=message,
            match=match,
        )

    def _check_subprocess_call(self, node: ast.Call, label: str) -> None:
        for keyword in node.keywords:
            if keyword.arg == "shell":
                value = keyword.value
                if isinstance(value, ast.Constant) and value.value is True:
                    self._add(node, "shell-true", "subprocess call with shell=True", label)
        candidates: list[ast.expr] = [node.args[0]] if node.args else []
        for keyword in node.keywords:
            if keyword.arg in {"args", "command"}:
                candidates.append(keyword.value)
        for candidate in candidates:
            if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                self._add(
                    node,
                    "subprocess-string-command",
                    "subprocess invoked with a literal string command",
                    candidate.value[:80],
                )
                break
            if isinstance(candidate, ast.JoinedStr):
                self._add(
                    node,
                    "subprocess-string-command",
                    "subprocess invoked with an interpolated string command",
                    label,
                )
                break

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in {"eval", "exec"}:
                self._add(
                    node,
                    "dangerous-builtin",
                    f"dangerous builtin {func.id}() call",
                    f"{func.id}()",
                )
            elif func.id in self.pickle_functions:
                self._add(
                    node,
                    "pickle-deserialization",
                    "unsafe pickle deserialization call",
                    f"{func.id}()",
                )
            elif func.id in self.yaml_functions:
                self._add(
                    node,
                    "yaml-load",
                    "unsafe yaml.load() call (use safe_load)",
                    f"{func.id}()",
                )
            elif func.id in self.weak_hash_functions:
                self._add(
                    node,
                    "weak-crypto",
                    "weak hash algorithm (MD5/SHA-1) call",
                    f"{func.id}()",
                )
            elif func.id in self.subprocess_functions:
                self._check_subprocess_call(node, f"{func.id}()")
            elif func.id in self.os_shell_functions:
                self._add(
                    node,
                    "os-shell",
                    f"OS shell command via {func.id}()",
                    f"{func.id}()",
                )
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            base = _attr_root_name(func.value)
            if base in self.pickle_modules and attr in {"load", "loads"}:
                self._add(
                    node,
                    "pickle-deserialization",
                    "unsafe pickle deserialization call",
                    f"{base}.{attr}()",
                )
            elif base in self.yaml_modules and attr == "load":
                self._add(
                    node,
                    "yaml-load",
                    "unsafe yaml.load() call (use safe_load)",
                    f"{base}.load()",
                )
            elif base in self.hashlib_modules and attr in {"md5", "sha1"}:
                self._add(
                    node,
                    "weak-crypto",
                    "weak hash algorithm (MD5/SHA-1) call",
                    f"{base}.{attr}()",
                )
            elif base in self.hashlib_modules and attr == "new" and node.args:
                first = node.args[0]
                if (
                    isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                    and first.value.lower() in {"md5", "sha1"}
                ):
                    self._add(
                        node,
                        "weak-crypto",
                        "weak hash algorithm via hashlib.new()",
                        f"{base}.new({first.value!r})",
                    )
            elif base in self.subprocess_modules and attr in _SUBPROCESS_CALLS:
                self._check_subprocess_call(node, f"{base}.{attr}()")
            elif base in self.os_modules and attr in _OS_SHELL_CALLS:
                self._add(
                    node,
                    "os-shell",
                    f"OS shell command via {base}.{attr}()",
                    f"{base}.{attr}()",
                )
        self.generic_visit(node)


def _scan_python_ast(rel: str, text: str, findings: list[SecurityFinding]) -> None:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        _add_finding(
            findings,
            code="python-syntax-error",
            path=rel,
            line=exc.lineno or 1,
            message="could not parse production Python file for security AST scan",
            match=exc.msg,
        )
        return
    _PythonSecurityVisitor(rel, findings).visit(tree)


def _narrow_exempt(finding: SecurityFinding, text: str) -> bool:
    if finding.path != ANDROID_BUILDER_PATH:
        return False
    if finding.code not in {"debuggable-true", "debug-signing", "debug-keystore"}:
        return False
    release_guards = (
        "bundleRelease",
        "resolve_release_signing",
        "app-debug.apk",
    )
    if not all(token in text for token in release_guards):
        return False
    if re.search(r"debuggable\s*(?:=\s*)?false", text) is None:
        return False
    lines = text.splitlines()
    line_index = max(0, min(len(lines) - 1, finding.line - 1))
    line_text = lines[line_index].strip() if lines else ""
    if finding.code == "debuggable-true":
        window = "\n".join(lines[max(0, line_index - 6) : line_index + 7])
        return (
            re.fullmatch(r"debuggable\s*(?:=\s*)?true", line_text) is not None
            and re.search(r"debuggable\s*(?:=\s*)?false", window) is not None
        )
    if finding.code == "debug-signing":
        if re.fullmatch(r'gradle_task\s*=\s*"assembleDebug"', line_text) is None:
            return False
        window = "\n".join(lines[max(0, line_index - 8) : line_index + 8])
        return (
            re.search(r'gradle_task\s*=\s*"bundleRelease"', window) is not None
            and 'if variant == "release"' in window
        )
    # debug-keystore: only the known keytool/apksigner debug snippet lines in
    # the test-copy branch, never an arbitrary debug signing line.
    if line_text in {
        '"androiddebugkey",',
        '"CN=Android Debug,O=Android,C=US",',
        '"pass:android",',
    }:
        return True
    return (
        "debug.keystore" in line_text
        and "USERPROFILE" in line_text
        and "Path(" in line_text
    )
def scan_paths(
    root: Path = REPO_ROOT, paths: Sequence[str] | None = None
) -> tuple[list[SecurityFinding], int]:
    """Scan selected or default production paths. Returns (findings, files_scanned)."""
    root = root.resolve()
    files = _iter_files(root, paths)
    findings: list[SecurityFinding] = []
    texts: dict[str, str] = {}
    for path in files:
        rel = _rel(path, root)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        texts[rel] = text
        if path.suffix.lower() == ".py":
            _scan_python_ast(rel, text, findings)
        if rel not in PATTERN_DEFINITION_FILES:
            _scan_text_rules(rel, text, findings)
    findings = [
        finding for finding in findings if not _narrow_exempt(finding, texts.get(finding.path, ""))
    ]
    unique = {(item.path, item.line, item.code, item.message): item for item in findings}
    return sorted(
        unique.values(), key=lambda item: (item.path, item.line, item.code, item.message)
    ), len(files)


def verify_required_tests(root: Path = REPO_ROOT) -> list[SecurityFinding]:
    """Fail if required named security regression tests are missing."""
    root = root.resolve()
    findings: list[SecurityFinding] = []
    for label, rel, test_names in REQUIRED_REGRESSION_TESTS:
        path = root / rel
        if not path.is_file():
            findings.append(
                SecurityFinding(
                    code="missing-security-test",
                    path=rel,
                    line=0,
                    message=f"required {label} regression test file is missing",
                )
            )
            continue
        text = path.read_text(encoding="utf-8")
        defined = set(re.findall(r"^\s*def\s+(test_[A-Za-z0-9_]+)\s*\(", text, re.MULTILINE))
        for name in test_names:
            if name not in defined:
                findings.append(
                    SecurityFinding(
                        code="missing-security-test",
                        path=rel,
                        line=0,
                        message=f"required {label} regression test is missing: {name}",
                    )
                )
    return findings


def allowlisted_findings() -> list[dict[str, Any]]:
    return [
        {
            "code": entry.code,
            "path": entry.path,
            "line": entry.line,
            "reason": entry.reason,
        }
        for entry in sorted(ALLOWLIST, key=lambda item: (item.path, item.line, item.code))
    ]


def collect_findings(
    root: Path = REPO_ROOT,
    paths: Sequence[str] | None = None,
    *,
    check_required_tests: bool = True,
) -> list[SecurityFinding]:
    findings, _files = scan_paths(root, paths)
    if check_required_tests:
        findings.extend(verify_required_tests(root))
    return findings


def _payload(
    root: Path,
    findings: list[SecurityFinding],
    files_scanned: int,
) -> dict[str, Any]:
    return {
        "ok": not findings,
        "root": str(root.resolve()),
        "files_scanned": files_scanned,
        "findings": [finding.to_dict() for finding in findings],
        "allowlist": allowlisted_findings(),
        "narrow_exemptions": list(NARROW_EXEMPTIONS),
        "required_tests_checked": len(REQUIRED_REGRESSION_TESTS),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="run the gate read-only (default behavior)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="repository root for relative paths and required test lookup",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="emit deterministic JSON report",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="optional explicit files/directories to scan instead of default roots",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    root = args.root.resolve()
    paths = list(args.paths) if args.paths else None
    findings, files_scanned = scan_paths(root, paths)
    findings.extend(verify_required_tests(root))
    payload = _payload(root, findings, files_scanned)
    if args.json_output:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif findings:
        for finding in findings:
            print(f"[FAIL] {finding.format()}", file=sys.stderr)
        print(
            f"[FAIL] security gate: {len(findings)} finding(s) in {files_scanned} file(s)",
            file=sys.stderr,
        )
    else:
        print(
            f"[OK] security gate passed: {files_scanned} files scanned, "
            f"{len(REQUIRED_REGRESSION_TESTS)} required regression groups present"
        )
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
